#!/usr/bin/env python3
"""
Jarvis - Asistente de Voz Personal
Punto de entrada principal con interfaz gráfica.
"""
import sys
import os
import logging
import signal
import math
import random
import time
import threading
from dataclasses import dataclass
from pathlib import Path

import tkinter as tk
from PIL import Image

# Hotkey global (Right Ctrl) - Windows API
try:
    import win32api
    import win32con
    import win32gui
    HOTKEY_AVAILABLE = True
except ImportError:
    HOTKEY_AVAILABLE = False

# Add src to path
sys.path.insert(0, str(Path(__file__).parent / "src"))

from src.config import load_config
from src.audio import create_audio_processor, AudioLevel
from src.commands import create_parser, create_executor
from src.tts import create_tts
from src.ui_web import WebInterface, STATE_IDLE, STATE_LISTENING, STATE_SPEAKING

# Hotkey ID único
HOTKEY_ID = 0x1234
VK_RCONTROL = 0xA3  # Right Control key


@dataclass
class GUIState:
    """Estado hilo-safe para actualizaciones de GUI."""
    audio_level: float = 0.0
    status: str = "Escuchando..."  # Escuchando, Procesando, Hablando, Confirmación
    wake_word_active: bool = False


class Jarvis:
    """Clase principal del asistente Jarvis."""

    def __init__(self):
        self.config = load_config()
        self.logger = logging.getLogger(__name__)
        self._setup_logging()

        # Inicializar componentes
        self.tts = create_tts()
        self.parser = create_parser()
        self.executor = create_executor(
            tts_callback=self._tts_callback,
            shutdown_callback=self._shutdown_callback
        )

        # Estado
        self.running = False
        self.audio_processor = None
        self.ui = None
        self.gui_thread = None
        self.gui_state = GUIState()
        self.state_lock = threading.Lock()
        self._pending_confirmation = False
        self._stopped = False

        # NUEVO: Estado para verbos pendientes (abre, busca, cierra sin target)
        self._pending_verb = None           # El verbo almacenado ("abre", "busca", etc.)
        self._command_timeout = 5.0         # Abortar instrucciones que excedan este tiempo
        self._tts_watch_active = False      # Evita múltiples vigilantes de TTS

        # Configurar manejadores de señal
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)

        # Hotkey global (Right Ctrl) - solo en Windows con pywin32
        self._hotkey_registered = False
        self._hotkey_thread = None
        if HOTKEY_AVAILABLE:
            self._register_hotkey()

    def _register_hotkey(self):
        """Registra hotkey global Right Ctrl para activar escucha sin wake word."""
        try:
            self._hotkey_hwnd = None
            # Crear ventana y registrar hotkey en ESTE hilo (main thread)
            wc = win32gui.WNDCLASS()
            wc.lpfnWndProc = self._hotkey_wnd_proc
            wc.lpszClassName = "JarvisHotkeyWindow"
            wc.hInstance = win32api.GetModuleHandle(None)
            class_atom = win32gui.RegisterClass(wc)
            self._hotkey_hwnd = win32gui.CreateWindow(
                class_atom, "JarvisHotkey", 0, 0, 0, 0, 0, 0, 0, wc.hInstance, None
            )
            
            if self._hotkey_hwnd:
                result = win32gui.RegisterHotKey(self._hotkey_hwnd, HOTKEY_ID, 0, VK_RCONTROL)
                if result:
                    self._hotkey_registered = True
                    self.logger.info("Hotkey Right Ctrl registrado correctamente")
                    # Iniciar bucle de mensajes en hilo separado
                    self._hotkey_thread = threading.Thread(target=self._hotkey_message_loop, daemon=True)
                    self._hotkey_thread.start()
                else:
                    self.logger.warning("No se pudo registrar hotkey Right Ctrl (¿ya en uso?)")
        except Exception as e:
            self.logger.warning(f"Error registrando hotkey: {e}")

    def _hotkey_message_loop(self):
        """Bucle de mensajes para recibir WM_HOTKEY."""
        try:
            win32gui.PumpMessages()
        except Exception as e:
            self.logger.error(f"Error en hotkey message loop: {e}")

    def _hotkey_wnd_proc(self, hwnd, msg, wparam, lparam):
        """Procesa mensajes de la ventana oculta - WM_HOTKEY."""
        if msg == win32con.WM_HOTKEY and wparam == HOTKEY_ID:
            # Hotkey presionado - activar escucha inmediata
            self.logger.info("Hotkey Right Ctrl detectado - activando escucha")
            self._on_hotkey_activated()
            return 0
        return win32gui.DefWindowProc(hwnd, msg, wparam, lparam)

    def _on_hotkey_activated(self):
        """Callback cuando se presiona Right Ctrl - inicia escucha directa."""
        if not self.running or not self.audio_processor:
            return
        # Solo activar si no está ya hablando o procesando
        with self.state_lock:
            current_status = self.gui_state.status
        if current_status in ("Hablando", "Procesando...", "Confirmación requerida"):
            return
        # Simular wake word detectada pero sin respuesta hablada
        self._update_gui_state(status="¡Escucha activada!", wake_active=True)
        threading.Timer(1.0, lambda: self._update_gui_state(wake_active=False)).start()
        # Forzar al audio processor a escuchar un comando (bypass wake word)
        if hasattr(self.audio_processor, 'force_listen'):
            self.audio_processor.force_listen()
        else:
            # Fallback: simular detección de wake word
            self._on_wake_word()

    def _setup_logging(self):
        """Configurar registro: solo archivo timestampado en carpeta logs/, sin salida por consola."""
        log_config = self.config.get('logging', {})
        level = getattr(logging, log_config.get('level', 'INFO'))

        # Determinar directorio base: en exe usar directorio del exe, en script usar directorio del script
        if getattr(sys, 'frozen', False):
            base_dir = Path(sys.executable).parent
        else:
            base_dir = Path(__file__).parent

        # Crear carpeta logs si no existe
        logs_dir = base_dir / 'logs'
        logs_dir.mkdir(exist_ok=True)

        # Archivo de log con timestamp: logs_YYYYMMDD_HHMMSS.log
        from datetime import datetime
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        log_file = logs_dir / f'logs_{timestamp}.log'
        file_handler = logging.FileHandler(log_file, encoding='utf-8', mode='w')
        file_handler.setLevel(level)
        file_format = logging.Formatter(
            '%(asctime)s | %(levelname)-8s | %(message)s',
            datefmt='%H:%M:%S'
        )
        file_handler.setFormatter(file_format)

        handlers = [file_handler]

        # Root logger - solo archivo, sin consola
        root_logger = logging.getLogger()
        root_logger.setLevel(level)
        root_logger.handlers = handlers

        # Silenciar TODAS las bibliotecas ruidosas
        logging.getLogger('speech_recognition').setLevel(logging.CRITICAL)
        logging.getLogger('urllib3').setLevel(logging.CRITICAL)
        logging.getLogger('pyttsx3').setLevel(logging.CRITICAL)
        logging.getLogger('comtypes').setLevel(logging.CRITICAL)
        logging.getLogger('PIL').setLevel(logging.CRITICAL)
        logging.getLogger('asyncio').setLevel(logging.CRITICAL)

    def _signal_handler(self, signum, frame):
        """Manejar señales de shutdown."""
        self.logger.info("Recibida señal %d, apagando...", signum)
        self.stop()

    def start(self):
        """Iniciar Jarvis con interfaz gráfica."""
        self.logger.info("=" * 50)
        self.logger.info("Iniciando Jarvis...")
        self.logger.info("Palabra de activación: '%s'", self.config['audio']['wake_word'])
        self.logger.info("=" * 50)

        self.running = True

        # Iniciar GUI en hilo principal (necesario para tkinter)
        self._start_gui()

        # Crear y start procesador de audio con callback de nivel de audio
        self.audio_processor = create_audio_processor(
            on_wake_word=self._on_wake_word,
            on_command=self._on_command,
            on_audio_level=self._on_audio_level,
            is_busy=self.tts.is_busy
        )
        self.audio_processor.start_listening()

        # Hablar mensaje de inicio después de calibrar el micrófono
        self.tts.speak("A su servicio")

        wake_word = self.config['audio']['wake_word'].capitalize()
        self.logger.info("Jarvis está escuchando... Di '%s' para activar.", wake_word)

        # Ejecutar mainloop de GUI
        try:
            self._run_gui()
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()

    def _start_gui(self):
        """Iniciar la interfaz web (index.html) o Tkinter como respaldo."""
        ui_cfg = self.config.get('ui', {}) or {}
        mode = str(ui_cfg.get('mode', 'web')).lower()

        # Obtener directorio base (funciona en script y en exe empaquetado)
        if getattr(sys, 'frozen', False):
            base_dir = Path(sys._MEIPASS)
        else:
            base_dir = Path(__file__).parent

        if mode != 'tk' and WebInterface.is_available(self.config):
            try:
                self.ui = WebInterface(self.config, project_dir=base_dir)
                self.ui.start()
                self.logger.info("Interfaz web iniciada en %s", self.ui.url)
                return
            except Exception as e:
                self.logger.error("No se pudo iniciar la interfaz web: %s", e)
                import traceback
                self.logger.error("Traceback: %s", traceback.format_exc())
                self.ui = None

        # Respaldo: GUI Tkinter clásica
        self.logger.info("Usando interfaz Tkinter de respaldo")
        self.gui_thread = threading.Thread(target=self._gui_main, daemon=True)
        self.gui_thread.start()
        # Dar tiempo a la GUI para inicializarse
        time.sleep(0.5)

    def _gui_main(self):
        """Función principal GUI - ejecuta en hilo separado."""
        try:
            self.root = tk.Tk()
            self.root.title("Jarvis")
            self.root.geometry("400x400")
            self.root.minsize(250, 250)
            self.root.resizable(True, True)
            self.root.configure(bg='#0d0d1a')
            self.root.attributes('-topmost', True)
            self.root.attributes('-alpha', 0.95)

            # Icono de la ventana (funciona en script y en exe)
            try:
                if getattr(sys, 'frozen', False):
                    icon_path = Path(sys._MEIPASS) / 'graphics' / 'icon.ico'
                else:
                    icon_path = Path(__file__).parent / 'graphics' / 'icon.ico'
                if icon_path.is_file():
                    self.root.iconbitmap(str(icon_path))
            except Exception:
                pass

            # Centrar ventana
            self.root.update_idletasks()
            x = (self.root.winfo_screenwidth() // 2) - 200
            y = (self.root.winfo_screenheight() // 2) - 200
            self.root.geometry(f'400x400+{x}+{y}')

            # Canvas para visualización con imagen de fondo
            self.canvas = tk.Canvas(
                self.root,
                bg='#0d0d1a',
                highlightthickness=0
            )
            self.canvas.pack(fill='both', expand=True, padx=20, pady=20)
            # Cargar imagen de fondo (graphics/Interfaz.png) si existe
            try:
                img_path = os.path.join(os.path.dirname(__file__), 'graphics', 'Interfaz.png')
                if os.path.isfile(img_path):
                    bg_img = Image.open(img_path)
                    # Redimensionar al tamaño actual del canvas (se actualizará en _animate)
                    self._bg_image_original = bg_img
                else:
                    self._bg_image_original = None
            except Exception as e:
                self.logger.error("Error cargando imagen de fondo: %s", e)
                self._bg_image_original = None
            # Etiqueta de estado
            self.status_var = tk.StringVar(value="Escuchando...")
            self.status_label = tk.Label(
                self.root,
                textvariable=self.status_var,
                font=('Segoe UI', 11),
                fg='#00d4ff',
                bg='#0d0d1a'
            )
            self.status_label.pack(pady=(0, 15))

            # Variables de animación
            self._animation_running = True
            self._wave_phase = 0
            self._pulse_phase = 0
            self._minimized = False

            # Manejar cambios de estado de ventana
            self.root.bind('<Unmap>', self._on_minimize)
            self.root.bind('<Map>', self._on_restore)

            # Iniciar bucle de animación
            self._animate()

            # Manejar cierre de ventana
            self.root.protocol("WM_DELETE_WINDOW", self._on_gui_close)

            # Iniciar mainloop de tkinter
            self.root.mainloop()

        except Exception as e:
            self.logger.error("Error GUI: %s", e)

    def _on_minimize(self, event):
        """Manejar minimización - PARAR animación para ahorrar recursos."""
        if event.widget == self.root:
            self._minimized = True
            self._animation_running = False
            self.logger.debug("GUI minimizada - animación pausada")

    def _on_restore(self, event):
        """Manejar restauración - REANUDAR animación."""
        if event.widget == self.root:
            self._minimized = False
            self._animation_running = True
            self.logger.debug("GUI restaurada - animación reanudada")
            self.root.after(0, self._animate)

    def _animate(self):
        """Bucle de dibujo: visualizador inspirado en interfaz.html.

        4 capas de ondas fluidas + 34 partículas SoA + anillos concéntricos
        + núcleo radial + eje horizontal. Tema oscuro #0d0d1a.
        Se pausa al minimizar (_minimized=True) para ahorrar CPU."""
        if not self._animation_running or not hasattr(self, 'canvas') or self._minimized:
            return

        try:
            # Obtener estado actual hilo-safe
            with self.state_lock:
                status = self.gui_state.status
                wake_active = self.gui_state.wake_word_active
                audio_level = self.gui_state.audio_level

            # Actualizar etiqueta de estado
            if hasattr(self, 'status_var'):
                self.status_var.set(status)

            # Incrementar fases globales
            self._wave_phase += 0.08
            self._pulse_phase += 0.10

            # Limpiar canvas
            self.canvas.delete("all")

            width = max(self.canvas.winfo_width(), 1)
            height = max(self.canvas.winfo_height(), 1)
            center_x, center_y = width / 2, height / 2

            # ===== COLORES SEGÚN ESTADO =====
            if wake_active:
                main_color = '#ff6b6b'      # Rojo activado
                particle_color = '#ff3333'
                ring_color = '#ff3333'
            elif self._pending_confirmation:
                main_color = '#ffaa00'      # Naranja confirmación
                particle_color = '#ff8800'
                ring_color = '#ff6600'
            elif status == "Hablando":
                main_color = '#00ff88'      # Verde hablando
                particle_color = '#00cc6a'
                ring_color = '#00aa55'
            else:
                main_color = '#00d4ff'      # Azul escuchando
                particle_color = '#00aaff'
                ring_color = '#00ccff'

            # Factor de escala y offset (proporcional a ventana actual)
            scale = min(width, height) / 1000.0
            scale = max(0.5, min(2.0, scale))  # clamped [0.5, 2.0]

            # ===== 4 CAPAS DE ONDES FLUIDAS =====
            # Cada capa: seno/coseno superpuesto con 3 frecuencias + envolvente gaussiana
            max_base_amp = height * 0.24 * audio_level  # amplitude reactiva al audio

            wave_start_x = width * 0.06
            wave_end_x = width * 0.94
            wave_center_y = height / 2

            SEGMENTS = 140
            POINT_COUNT = SEGMENTS + 1

            for layer_idx, layer_config in enumerate([
                # Layer 0: onda trasera magenta/violeta
                {'freq': [3.3, 5.9, 8.6], 'speed': [4.6, 3.5, 5.8], 'phase': 1.2,
                 'stroke': '#d67ac6', 'width': 2.0},

                # Layer 1: onda secundaria azul eléctrico
                {'freq': [4.2, 6.8, 9.4], 'speed': [-5.2, 4.1, -6.4], 'phase': 2.7,
                 'stroke': '#d77aff', 'width': 1.7},

                # Layer 2: onda principal frontal cian (la más intensa)
                {'freq': [3.7, 7.5, 11.2], 'speed': [6.6, -5.3, 7.8], 'phase': 0.4,
                 'stroke': self._hex_from_rgba('rgba(170,252,255,0.98)'), 'width': 2.4},

                # Layer 3: onda armónica aguda rosa neón
                {'freq': [5.1, 8.8, 12.6], 'speed': [-7.1, -4.6, 8.4], 'phase': 4.1,
                 'stroke': '#ff46af', 'width': 1.6},
            ]):
                # Calcular amplitud base para esta capa
                layer_amp_factor = 1.0 - (layer_idx * 0.25)  # capas superiores más débiles
                layer_max_amp = max_base_amp * layer_amp_factor

                # Tabla precalculada de puntos (mismo algoritmo que HTML)
                yBuffer = [0.0] * POINT_COUNT
                for i in range(POINT_COUNT):
                    t = i / SEGMENTS
                    normX = (t - 0.5) * 2
                    gauss = math.exp(-(normX * 2.15) ** 2)
                    taper = math.pow(math.sin(t * math.pi), 0.6)
                    env = gauss * taper

                    w = (math.sin(normX * layer_config['freq'][0] + self._wave_phase * layer_config['speed'][0]) +
                         math.sin(normX * layer_config['freq'][1] + self._wave_phase * layer_config['speed'][1]) * 0.55 +
                         math.cos(normX * layer_config['freq'][2] + self._wave_phase * layer_config['speed'][2]) * 0.3) * 0.54054
                    yBuffer[i] = wave_center_y + w * layer_max_amp * env

                # Cuerpo translúcido de la onda (fill)
                # Simplificado: draw como área fill con coordenadas
                points = [wave_start_x, wave_center_y]
                for i in range(POINT_COUNT):
                    points.extend([wave_start_x + (wave_end_x - wave_start_x) * i / SEGMENTS, yBuffer[i]])
                points.extend([wave_end_x, wave_center_y])

                # Fill con color degradado - aproximación Tkinter
                # Usaremos una serie de rectángulos superpuestos con alpha simulado
                segment_width = (wave_end_x - wave_start_x) / SEGMENTS
                for i in range(SEGMENTS):
                    # Color interpolado entre stops 0 y 1 para simplicidad
                    t = i / SEGMENTS
                    r = int(79 + (255-79) * t / 5)  # approximate
                    g = int(172 + (147-172) * t / 5)
                    b = int(255 + (0-255) * t / 5)
                    c = f'#{r:02x}{g:02x}{b:02x}'
                    alpha = 0.1 + (0.3 - 0.1) * t / SEGMENTS  # rough gradient
                    # Tkinter no soporta alpha directo en fill, usaremos sobreposición
                    self.canvas.create_rectangle(
                        wave_start_x + i * segment_width, wave_center_y,
                        wave_start_x + (i+1) * segment_width, yBuffer[i],
                        fill=c, outline='')

                # Halo exterior ancho (stroke grueso) - color convertido a hex
                self.canvas.create_line(wave_start_x, wave_center_y,
                    wave_end_x, wave_center_y,
                    fill=self._hex_from_rgba('rgba(79, 172, 254, 0.18)'),
                    width=max(1, int(3.4 * scale)), smooth=True)

                # Filo luminoso central
                self.canvas.create_line(wave_start_x, wave_center_y,
                    wave_end_x, wave_center_y,
                    fill=layer_config['stroke'],
                    width=max(1, int(layer_config['width'] * scale)), smooth=True)

            # ===== 34 PARTÍCULAS SOA (Structure of Arrays) =====
            PARTICLE_COUNT = 34
            if not hasattr(self, '_particle_initialized'):
                # Inicializar partículas una sola vez
                self._particle_phase = [0.0] * PARTICLE_COUNT
                self._particle_x = [0.0] * PARTICLE_COUNT
                self._particle_y = [0.0] * PARTICLE_COUNT
                self._particle_vx = [0.0] * PARTICLE_COUNT
                self._particle_vy = [0.0] * PARTICLE_COUNT
                self._particle_radius = [0.0] * PARTICLE_COUNT
                self._particle_alpha = [0.0] * PARTICLE_COUNT
                self._particle_type = [0] * PARTICLE_COUNT  # 0=magenta, 1=cian
                for i in range(PARTICLE_COUNT):
                    angle = (i / PARTICLE_COUNT) * math.pi * 2 + self._pulse_phase
                    dist = 0.5 + 0.5 * (i % 7) / 7
                    self._particle_x[i] = center_x + width * 0.44 * math.cos(angle) * dist
                    self._particle_y[i] = center_y + height * 0.25 * math.sin(angle) * dist
                    self._particle_vx[i] = (random.random() - 0.5) * 0.65
                    self._particle_vy[i] = (random.random() - 0.5) * 0.45 - 0.14
                    self._particle_radius[i] = 4 + (i % 7) * 1
                    self._particle_alpha[i] = 0.25 + (i % 3) * 0.2
                    self._particle_type[i] = 1 if i % 2 == 0 else 0
                self._particle_initialized = True

            speed_mult = (1 + audio_level * 2.1) * scale
            alpha_energy = 0.65 + audio_level * 0.55
            scale_energy = (0.9 + audio_level * 0.35) * scale

            for i in range(PARTICLE_COUNT):
                # Movimiento con velocidad y oscilación sutil
                self._particle_phase[i] = self._particle_phase[i] + 0.01 if hasattr(self, '_particle_phase') else 0
                x = self._particle_x[i] + self._particle_vx[i] * speed_mult
                y = self._particle_y[i] + self._particle_vy[i] * speed_mult + math.sin(self._wave_phase * 4.2) * 0.26 * scale

                # Wrap alrededor cuando sale del área
                spreadX = width * 0.44
                spreadY = height * 0.25
                dx = x - center_x
                dy = y - center_y
                if dx > spreadX or dx < -spreadX or dy > spreadY or dy < -spreadY:
                    angle = (self._wave_phase) * math.pi * 2
                    dist = 0.65 + (i % 7) / 7 * 0.3
                    x = center_x + math.cos(angle) * spreadX * dist
                    y = center_y + math.sin(angle) * spreadY * dist

                self._particle_x[i] = x
                self._particle_y[i] = y

                # Twinkle / brillo
                twinkle = 0.5 + 0.5 * math.sin(self._wave_phase * 6.4 + i)
                alpha = self._particle_alpha[i] * twinkle * alpha_energy
                size = self._particle_radius[i] * scale_energy * 2
                half_size = size * 0.5

                # Color según tipo
                if self._particle_type[i] == 1:  # cian
                    particle_rgb = particle_color.lstrip('#')
                    p_color = self._hex_from_components(
                        int(particle_rgb[0:2], 16),
                        int(particle_rgb[2:4], 16),
                        int(particle_rgb[4:6], 16),
                        min(1.0, alpha),
                    )
                else:  # magenta
                    p_color = self._hex_from_components(255, 0, 127, min(1.0, alpha))

                # Dibujar partícula como óvalo
                # Tkinter no soporta alpha en create_oval fill directamente, simulamos
                self.canvas.create_oval(
                    x - half_size, y - half_size,
                    x + half_size, y + half_size,
                    fill=p_color, outline='')

            # ===== ANILLOS CONCÉNTRICOS =====
            base_radius = min(width, height) * 0.14
            step_radius = min(width, height) * 0.074
            energy_factor = 0.75 + audio_level * 0.45
            ring_pulse_scale = min(width, height) / 700.0

            # Núcleo luminoso
            core_glow_radius = min(width, height) * 0.22
            self.canvas.create_oval(
                center_x - core_glow_radius, center_y - core_glow_radius,
                center_x + core_glow_radius, center_y + core_glow_radius,
                fill=self._hex_from_rgba('rgba(79, 172, 254, 0.18)'), outline='')

            for i in range(5):
                progress = i * 0.25
                pulse_offset = math.sin(self._pulse_phase * 3.6 - i * 0.65) * (6.5 * ring_pulse_scale) * (0.5 + audio_level)
                radius = base_radius + i * step_radius + pulse_offset + audio_level * ((18 + i * 9) * ring_pulse_scale)
                alpha = (0.14 - progress * 0.095) * energy_factor
                final_alpha = alpha if alpha > 0.015 else 0.015

                if i >= 2:
                    # Anillos laterales (solo los 2 externos tienen arco parcial)
                    arc_spread = math.pi * (0.42 - (i - 2) * 0.05)
                    # Anillo superior parcial
                    self.canvas.create_arc(
                        center_x - radius, center_y - radius,
                        center_x + radius, center_y + radius,
                        start=-arc_spread, extent=arc_spread * 2,
                        style='arc', outline=self._hex_from_components(130, 195, 255, final_alpha * 1.15),
                        width=max(1, int((1.5 + (5 - i) * 0.4) * scale))
                    )
                    # Anillo inferior parcial
                    self.canvas.create_arc(
                        center_x - radius, center_y - radius,
                        center_x + radius, center_y + radius,
                        start=math.pi - arc_spread, extent=arc_spread * 2,
                        style='arc', outline=self._hex_from_components(130, 195, 255, final_alpha * 1.15),
                        width=max(1, int((1.5 + (5 - i) * 0.4) * scale))
                    )
                else:
                    # Anillos internos completos
                    self.canvas.create_oval(
                        center_x - radius, center_y - radius,
                        center_x + radius, center_y + radius,
                        outline=self._hex_from_components(150, 210, 255, final_alpha * 1.3),
                        width=max(1, int((2.5 - i * 0.5) * scale))
                    )

            # ===== EJE HORIZONTAL CENTRAL =====
            self.canvas.create_line(
                wave_start_x, center_y, width * 0.94, center_y,
                fill=self._hex_from_components(0, 242, 254, 0.45), width=max(1, int(1.1 * scale)), smooth=True)

            # ===== PUNTO INDICADOR EN ESQUINA =====
            dot_x = width - 30
            dot_y = 30
            dot_size = 8 + int(4 * math.sin(self._pulse_phase * 2))
            self.canvas.create_oval(
                dot_x - dot_size//2, dot_y - dot_size//2,
                dot_x + dot_size//2, dot_y + dot_size//2,
                fill=main_color, outline='')

            # ===== ETIQUETA "J" CENTRAL OPCIONAL =====
            # Solo si no hay audio activo o en estados específicos
            # (comentado para mantener foco en el visualizer puros)
            '''
            base_size = int(min(width, height) * 0.35)
            pulse_size = base_size + int(8 * math.sin(self._pulse_phase * 1.5))
            # J principal
            self.canvas.create_text(
                center_x, center_y,
                text="J",
                font=('Segoe UI', pulse_size, 'bold'),
                fill=main_color
            )
            '''

            # Programar siguiente frame (~30 FPS para bajo consumo)
            if self._animation_running and not self._minimized:
                self.root.after(33, self._animate)

        except Exception as e:
            self.logger.error("Error animación: %s", e)
            if self._animation_running and not self._minimized:
                self.root.after(50, self._animate)

    def _blend(self, r: int, g: int, b: int, a: float) -> str:
        """Mezclar un color RGB con el fondo oscuro #0d0d1a según su alpha."""
        bg_r, bg_g, bg_b = 13, 13, 26
        r = int(r * a + bg_r * (1 - a))
        g = int(g * a + bg_g * (1 - a))
        b = int(b * a + bg_b * (1 - a))
        return f'#{r:02x}{g:02x}{b:02x}'

    def _hex_from_rgba(self, rgba_str: str) -> str:
        """Convierte un string rgba(r, g, b, a) a color hex simulando alpha sobre fondo oscuro."""
        parts = rgba_str.replace('rgba(', '').replace(')', '').split(',')
        r, g, b = int(parts[0]), int(parts[1]), int(parts[2])
        a = float(parts[3]) if len(parts) > 3 else 1.0
        return self._blend(r, g, b, a)

    def _hex_from_components(self, r: int, g: int, b: int, a: float) -> str:
        """Convierte componentes RGB y alpha a color hex simulando alpha sobre fondo oscuro."""
        return self._blend(r, g, b, a)

    def _run_gui(self):
        """Esperar a que la interfaz (web o Tkinter) termine."""
        if self.ui is not None:
            self.ui.wait()
            return
        if self.gui_thread:
            self.gui_thread.join()

    def _on_gui_close(self):
        """Manejar cierre de ventana GUI sin bloquear la interfaz."""
        self.logger.info("GUI cerrado por usuario")
        self._stopped = True
        self.running = False
        self._animation_running = False
        if hasattr(self, 'root'):
            try:
                self.root.destroy()
            except Exception:
                pass
        threading.Thread(target=self._cleanup, daemon=True).start()

    def _clear_pending_verb(self):
        """Limpiar el verbo pendiente almacenado."""
        self._pending_verb = None

    def _cleanup(self):
        """Liberar micrófono y motor de voz en segundo plano."""
        if self.audio_processor:
            try:
                self.audio_processor.stop_listening()
            except Exception:
                pass
        try:
            self.tts.stop()
        except Exception:
            pass
        self.logger.info("Jarvis detenido.")

    def _on_audio_level(self, level: AudioLevel):
        """Callback para actualizaciones de nivel de audio desde audio processor."""
        with self.state_lock:
            self.gui_state.audio_level = level.rms
        if self.ui is not None:
            self.ui.set_level(level.rms)

    def _update_gui_state(self, status: str = None, wake_active: bool = None):
        """Actualización hilo-safe del estado GUI."""
        with self.state_lock:
            if status is not None:
                self.gui_state.status = status
            if wake_active is not None:
                self.gui_state.wake_word_active = wake_active
            current_status = self.gui_state.status
            current_wake = self.gui_state.wake_word_active

        if self.ui is not None:
            if current_status == "Hablando":
                state = STATE_SPEAKING
            elif current_wake or current_status in ("Procesando...", "Confirmación requerida"):
                state = STATE_LISTENING
            else:
                state = STATE_IDLE
            self.ui.set_state(state, current_status)
            if current_status == "Hablando":
                self._schedule_tts_idle()

    def _schedule_tts_idle(self):
        """Volver a 'Escuchando...' cuando el TTS termine de hablar."""
        if getattr(self, '_tts_watch_active', False):
            return
        self._tts_watch_active = True

        def _watch():
            try:
                # Margen para que el hilo de voz tome el texto de la cola.
                time.sleep(0.6)
                deadline = time.time() + 90
                while time.time() < deadline:
                    try:
                        if not self.tts.is_busy():
                            break
                    except Exception:
                        break
                    time.sleep(0.15)
                with self.state_lock:
                    still_speaking = self.gui_state.status == "Hablando"
                if still_speaking:
                    self._update_gui_state(status="Escuchando...")
            finally:
                self._tts_watch_active = False

        threading.Thread(target=_watch, daemon=True).start()

    def stop(self):
        """Detener Jarvis de forma segura e idempotente."""
        if self._stopped:
            return
        self._stopped = True
        self.running = False
        self._animation_running = False

        self.logger.info("Deteniendo Jarvis...")

        # Desregistrar hotkey
        if self._hotkey_registered and HOTKEY_AVAILABLE and self._hotkey_hwnd:
            try:
                win32gui.UnregisterHotKey(self._hotkey_hwnd, HOTKEY_ID)
                self.logger.info("Hotkey Right Ctrl desregistrado")
            except Exception:
                pass

        if self.audio_processor:
            try:
                self.audio_processor.stop_listening()
            except Exception:
                pass

        try:
            self.tts.stop()
        except Exception:
            pass

        # Cerrar interfaz (web o Tkinter)
        if self.ui is not None:
            try:
                self.ui.close()
            except Exception:
                pass
        elif hasattr(self, 'root'):
            try:
                self.root.after(0, self.root.quit)
            except Exception:
                pass

        self.logger.info("Jarvis detenido.")

    def _shutdown_callback(self):
        """Callback para comando de auto-shutdown."""
        self.logger.info("Solicitud de auto-deshabilitación")
        self.stop()

    def _tts_callback(self, text: str):
        """Callback para TTS con voz masculina (confirmaciones)."""
        self._update_gui_state(status="Hablando")
        self.tts.speak_male(text, blocking=True)
        self._update_gui_state(status="Escuchando...")

    def _on_wake_word(self):
        """Callback cuando se detecta la palabra de activación."""
        self.logger.info("Palabra de activación detectada!")
        self._update_gui_state(status="¡Jarvis activado!", wake_active=True)
        # Sin respuesta hablada: así el comando se captura de inmediato
        threading.Timer(1.5, lambda: self._update_gui_state(wake_active=False)).start()

    def _on_command(self, text: str):
        """Callback cuando se reconoce un comando después de palabra de activación."""
        self.logger.info("Comando recibido: %s", text)
        self._update_gui_state(status="Procesando...")

        # NUEVO: Verificar si hay un verbo pendiente por combinar
        if self._pending_verb is not None:
            # Combinar con el comando actual
            text = f"{self._pending_verb} {text}".strip()
            self._clear_pending_verb()

        # Quitar la palabra de activación si viene incluida en la frase
        wake_word = self.config['audio']['wake_word'].lower()
        text = text.strip()
        if text.lower().startswith(wake_word):
            text = text[len(wake_word):].strip()
        if not text:
            self._update_gui_state(status="Escuchando...")
            return

        # Manejar confirmación pendiente antes de interpretar el comando
        if self._pending_confirmation:
            respuesta = text.lower()
            confirmed = any(palabra in respuesta.split() for palabra in ['sí', 'si', 'claro', 'ok', 'dale', 'afirmativo', 'confirmo'])

            if confirmed:
                success, message = self.executor.confirm_system_action(True)
            else:
                success, message = self.executor.confirm_system_action(False)

            self._pending_confirmation = False
            self._update_gui_state(status="Hablando")

            if success:
                self.tts.speak(message)
            else:
                self.tts.speak(f"Lo siento, {message.lower()}")
            return

        # Detectar si es un verbo corto sin target y almacenarlo como pending
        text_lower = text.lower()
        if self.parser.is_short_verb(text):
            # Almacenar verbo pendiente y esperar la continuación
            self._pending_verb = text_lower
            # No hablar nada - esperar la continuación
            self._update_gui_state(status="Escuchando...")
            return

        # Parsear comando
        parsed = self.parser.parse(text)
        if not parsed:
            # Si no es verbo pendiente conocido, hablar error
            if self._pending_verb is None:
                self._update_gui_state(status="Hablando")
                self.tts.speak("No entendí el comando. Inténtalo de nuevo.")
            # Si sí había verbo pendiente pero no se combinó, limpiarlo
            else:
                self._clear_pending_verb()
                self._update_gui_state(status="Escuchando...")
            return

        # Ejecutar comando con timeout de 5s (aborta instrucciones lentas)
        result_box = {}
        def _run_command():
            try:
                result_box['result'] = self.executor.execute(parsed)
            except Exception as exc:
                result_box['error'] = exc

        cmd_thread = threading.Thread(target=_run_command, daemon=True)
        cmd_thread.start()
        cmd_thread.join(self._command_timeout)

        if cmd_thread.is_alive():
            self.logger.warning(
                "Comando abortado por exceder %.0fs: %s",
                self._command_timeout, parsed.raw
            )
            self._update_gui_state(status="Hablando")
            self.tts.speak("La instrucción tardó demasiado, la cancelé.")
            return

        if 'error' in result_box:
            self.logger.error("Error ejecutando comando: %s", result_box['error'])
            self._update_gui_state(status="Hablando")
            self.tts.speak("Ocurrió un error al ejecutar el comando.")
            return

        success, message = result_box.get('result', (False, "Sin respuesta"))

        # Manejar solicitud de confirmación del sistema
        if parsed.action == 'system' and success and "¿Seguro" in message:
            self._pending_confirmation = True
            self._update_gui_state(status="Confirmación requerida")
            # TTS ya llamado via callback en executor
        else:
            # Hablar resultado
            self._update_gui_state(status="Hablando")
            if success:
                self.tts.speak(message)
            else:
                self.tts.speak(f"Lo siento, {message.lower()}")


def main():
    """Punto de entrada principal."""
    # Cambiar a directorio del script
    os.chdir(Path(__file__).parent)

    jarvis = Jarvis()
    jarvis.start()


if __name__ == "__main__":
    main()