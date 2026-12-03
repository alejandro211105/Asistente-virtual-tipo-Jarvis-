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
import time
import threading
import queue
from pathlib import Path
from dataclasses import dataclass

# Add src to path
sys.path.insert(0, str(Path(__file__).parent / "src"))

from src.config import load_config
from src.audio import create_audio_processor, AudioLevel
from src.commands import create_parser, create_executor
from src.tts import create_tts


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
        self._setup_logging()
        self.logger = logging.getLogger(__name__)
        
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
        self.gui_thread = None
        self.gui_state = GUIState()
        self.state_lock = threading.Lock()
        self._pending_confirmation = False
        self._confirmation_action = None
        self._stopped = False
        
        # Configurar manejadores de señal
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)
    
    def _setup_logging(self):
        """Configurar registro optimizado para bajo consumo de recursos."""
        log_config = self.config.get('logging', {})
        level = getattr(logging, log_config.get('level', 'WARNING'))  # Reducido a WARNING
        
        # Handler de consola solo (sin archivo para rendimiento)
        console_handler = logging.StreamHandler()
        console_handler.setLevel(level)
        console_format = logging.Formatter(
            '%(asctime)s | %(levelname)-8s | %(message)s',
            datefmt='%H:%M:%S'
        )
        console_handler.setFormatter(console_format)
        
        handlers = [console_handler]
        
        # En el .exe (sin consola) guardar registro en %LOCALAPPDATA%\Jarvis\jarvis.log
        if getattr(sys, 'frozen', False):
            try:
                log_dir = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'Jarvis'
                log_dir.mkdir(parents=True, exist_ok=True)
                file_handler = logging.FileHandler(log_dir / 'jarvis.log', encoding='utf-8')
                file_handler.setLevel(logging.INFO)
                file_handler.setFormatter(logging.Formatter(
                    '%(asctime)s | %(levelname)-8s | %(message)s'
                ))
                handlers.append(file_handler)
            except Exception:
                pass
        
        # Root logger
        root_logger = logging.getLogger()
        root_logger.setLevel(level)
        root_logger.handlers = handlers  # Reemplazar handlers
        
        # Reducir ruido de bibliotecas
        logging.getLogger('speech_recognition').setLevel(logging.ERROR)
        logging.getLogger('urllib3').setLevel(logging.ERROR)
        logging.getLogger('pyttsx3').setLevel(logging.ERROR)
    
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
            is_busy=lambda: self.tts.is_speaking
        )
        self.audio_processor.start_listening()
        
        # Hablar mensaje de inicio después de calibrar el micrófono
        wake_word = self.config['audio']['wake_word'].capitalize()
        self.tts.speak(f"{wake_word} activado. Di {wake_word} seguido de tu comando.")
        
        self.logger.info("Jarvis está escuchando... Di '%s' para activar.", wake_word)
        
        # Ejecutar mainloop de GUI
        try:
            self._run_gui()
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()
    
    def _start_gui(self):
        """Inicializar y start la GUI en un hilo separado."""
        self.gui_thread = threading.Thread(target=self._gui_main, daemon=True)
        self.gui_thread.start()
        # Dar tiempo a la GUI para inicializarse
        time.sleep(0.5)
    
    def _gui_main(self):
        """Función principal GUI - ejecuta en hilo separado."""
        try:
            import tkinter as tk
            from tkinter import ttk
            import math
            
            self.root = tk.Tk()
            self.root.title("Jarvis")
            self.root.geometry("400x400")
            self.root.minsize(250, 250)
            self.root.resizable(True, True)
            self.root.configure(bg='#1a1a2e')
            self.root.attributes('-topmost', True)  # Permanecer en primer plano
            
            # Centrar ventana
            self.root.update_idletasks()
            x = (self.root.winfo_screenwidth() // 2) - 200
            y = (self.root.winfo_screenheight() // 2) - 200
            self.root.geometry(f'400x400+{x}+{y}')
            
            # Canvas para visualización (se adapta al tamaño de la ventana)
            self.canvas = tk.Canvas(
                self.root, 
                bg='#1a1a2e', 
                highlightthickness=0
            )
            self.canvas.pack(fill='both', expand=True, padx=0, pady=(10, 0))
            
            # Etiqueta de estado
            self.status_var = tk.StringVar(value="Escuchando...")
            self.status_label = tk.Label(
                self.root,
                textvariable=self.status_var,
                font=('Segoe UI', 12),
                fg='#00d4ff',
                bg='#1a1a2e'
            )
            self.status_label.pack(pady=(0, 10))
            
            # Variables de animación
            self._animation_running = True
            self._wave_phase = 0
            
            # Iniciar bucle de animación
            self._animate()
            
            # Manejar cierre de ventana
            self.root.protocol("WM_DELETE_WINDOW", self._on_gui_close)
            
            # Iniciar mainloop de tkinter
            self.root.mainloop()
            
        except Exception as e:
            self.logger.error("Error GUI: %s", e)
    
    def _animate(self):
        """Bucle de dibujo: únicamente la J, adaptada al tamaño de la ventana."""
        if not self._animation_running or not hasattr(self, 'canvas'):
            return
        
        try:
            # Obtener estado actual hilo-safe
            with self.state_lock:
                status = self.gui_state.status
                wake_active = self.gui_state.wake_word_active
            
            # Actualizar etiqueta de estado
            if hasattr(self, 'status_var'):
                self.status_var.set(status)
            
            # Limpiar canvas
            self.canvas.delete("all")
            
            width = max(self.canvas.winfo_width(), 1)
            height = max(self.canvas.winfo_height(), 1)
            center_x, center_y = width / 2, height / 2
            
            # Color según estado
            if wake_active:
                color = '#ff6b6b'  # Rojo cuando detectada palabra de activación
            elif self._pending_confirmation:
                color = '#ffaa00'  # Naranja para confirmación
            elif status == "Hablando":
                color = '#00ff88'  # Verde cuando hablando
            else:
                color = '#00d4ff'  # Azul por defecto
            
            # Tamaño de la J proporcional al lado menor de la ventana
            size = int(min(width, height) * 0.45)
            self.canvas.create_text(
                center_x, center_y,
                text="J",
                font=('Segoe UI', size, 'bold'),
                fill=color
            )
            
            # Programar siguiente frame (~20 FPS para bajo CPU)
            if self._animation_running:
                self.root.after(50, self._animate)
                
        except Exception as e:
            self.logger.error("Error animación: %s", e)
            if self._animation_running:
                self.root.after(50, self._animate)
    
    def _run_gui(self):
        """Esperar a que el hilo GUI termine."""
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
    
    def _update_gui_state(self, status: str = None, wake_active: bool = None):
        """Actualización hilo-safe del estado GUI."""
        with self.state_lock:
            if status is not None:
                self.gui_state.status = status
            if wake_active is not None:
                self.gui_state.wake_word_active = wake_active
    
    def stop(self):
        """Detener Jarvis de forma segura e idempotente."""
        if self._stopped:
            return
        self._stopped = True
        self.running = False
        self._animation_running = False
        
        self.logger.info("Deteniendo Jarvis...")
        
        if self.audio_processor:
            try:
                self.audio_processor.stop_listening()
            except Exception:
                pass
        
        try:
            self.tts.stop()
        except Exception:
            pass
        
        # Cerrar GUI sin bloquear
        if hasattr(self, 'root'):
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
            self._confirmation_action = None
            self._update_gui_state(status="Escuchando...")
            
            if success:
                self.tts.speak(message)
            else:
                self.tts.speak(f"Lo siento, {message.lower()}")
            return
        
        # Parsear comando
        parsed = self.parser.parse(text)
        if not parsed:
            self.tts.speak("No entendí el comando. Inténtalo de nuevo.")
            self._update_gui_state(status="Escuchando...")
            return
        
        # Ejecutar comando
        success, message = self.executor.execute(parsed)
        
        # Manejar solicitud de confirmación del sistema
        if parsed.action == 'system' and success and "¿Seguro" in message:
            self._pending_confirmation = True
            self._confirmation_action = parsed.target
            self._update_gui_state(status="Confirmación requerida")
            # TTS ya llamado via callback en executor
        else:
            # Hablar resultado
            self._update_gui_state(status="Hablando")
            if success:
                self.tts.speak(message)
            else:
                self.tts.speak(f"Lo siento, {message.lower()}")
            self._update_gui_state(status="Escuchando...")


def main():
    """Punto de entrada principal."""
    # Cambiar a directorio del script
    os.chdir(Path(__file__).parent)
    
    jarvis = Jarvis()
    jarvis.start()


if __name__ == "__main__":
    main()