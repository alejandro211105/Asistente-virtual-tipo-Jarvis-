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
        
        # Root logger
        root_logger = logging.getLogger()
        root_logger.setLevel(level)
        root_logger.handlers = [console_handler]  # Reemplazar handlers
        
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
        
        # Hablar mensaje de inicio
        wake_word = self.config['audio']['wake_word'].capitalize()
        self.tts.speak(f"{wake_word} activado. Di {wake_word} seguido de tu comando.")
        
        # Crear y start procesador de audio con callback de nivel de audio
        self.audio_processor = create_audio_processor(
            on_wake_word=self._on_wake_word,
            on_command=self._on_command,
            on_audio_level=self._on_audio_level
        )
        self.audio_processor.start_listening()
        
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
            self.root.resizable(False, False)
            self.root.configure(bg='#1a1a2e')
            self.root.attributes('-topmost', True)  # Permanecer en primer plano
            
            # Centrar ventana
            self.root.update_idletasks()
            x = (self.root.winfo_screenwidth() // 2) - 200
            y = (self.root.winfo_screenheight() // 2) - 200
            self.root.geometry(f'400x400+{x}+{y}')
            
            # Canvas para visualización
            self.canvas = tk.Canvas(
                self.root, 
                width=400, 
                height=350, 
                bg='#1a1a2e', 
                highlightthickness=0
            )
            self.canvas.pack(pady=10)
            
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
            self._base_radius = 80
            self._max_wave_radius = 40
            self._num_waves = 5
            
            # Iniciar bucle de animación
            self._animate()
            
            # Manejar cierre de ventana
            self.root.protocol("WM_DELETE_WINDOW", self._on_gui_close)
            
            # Iniciar mainloop de tkinter
            self.root.mainloop()
            
        except Exception as e:
            self.logger.error("Error GUI: %s", e)
    
    def _animate(self):
        """Bucle de animación para visualización de audio."""
        if not self._animation_running or not hasattr(self, 'canvas'):
            return
        
        try:
            # Obtener estado actual hilo-safe
            with self.state_lock:
                audio_level = self.gui_state.audio_level
                status = self.gui_state.status
                wake_active = self.gui_state.wake_word_active
            
            # Actualizar etiqueta de estado
            if hasattr(self, 'status_var'):
                self.status_var.set(status)
            
            # Limpiar canvas
            self.canvas.delete("all")
            
            center_x, center_y = 200, 175
            
            # Color según estado
            if wake_active:
                base_color = '#ff6b6b'  # Rojo cuando detectada palabra de activación
                wave_color = '#ff4444'
            elif self._pending_confirmation:
                base_color = '#ffaa00'  # Naranja para confirmación
                wave_color = '#ff8800'
            elif status == "Hablando":
                base_color = '#00ff88'  # Verde cuando hablando
                wave_color = '#00cc66'
            else:
                base_color = '#00d4ff'  # Azul por defecto
                wave_color = '#0099cc'
            
            # Animar ondas basadas en nivel de audio
            self._wave_phase += 0.15
            
            for i in range(self._num_waves):
                # Calcular radio de onda con desfase de fase
                wave_offset = (i / self._num_waves) * 2 * math.pi
                radius = self._base_radius + math.sin(self._wave_phase + wave_offset) * self._max_wave_radius * max(audio_level, 0.1)
                
                # Nivel de audio afecta amplitud
                if audio_level > 0.05:
                    radius += audio_level * self._max_wave_radius * 2
                
                # Efecto alfa/desvanecimiento para ondas externas
                alpha_factor = 1.0 - (i / self._num_waves) * 0.7
                
                # Color de onda
                color_intensity = int(255 * alpha_factor * 0.5 + 50)
                wave_hex = f'#{color_intensity:02x}{color_intensity//3:02x}{color_intensity//2:02x}'
                
                self.canvas.create_oval(
                    center_x - radius, center_y - radius,
                    center_x + radius, center_y + radius,
                    outline=wave_hex if i % 2 == 0 else wave_color,
                    width=2 if i == 0 else 1,
                    dash=(4, 4) if i > 0 else None
                )
            
            # Dibujar círculo central
            inner_radius = self._base_radius // 2
            if audio_level > 0.1:
                inner_radius += int(audio_level * 20)
            
            # Pulsación central
            pulse = math.sin(self._wave_phase * 2) * 5
            inner_radius += int(pulse)
            
            self.canvas.create_oval(
                center_x - inner_radius, center_y - inner_radius,
                center_x + inner_radius, center_y + inner_radius,
                fill=base_color,
                outline='#ffffff',
                width=3
            )
            
            # Dibujar "J" en centro
            self.canvas.create_text(
                center_x, center_y,
                text="J",
                font=('Segoe UI', 48, 'bold'),
                fill='#1a1a2e'
            )
            
            # Programar siguiente frame (~30 FPS para bajo CPU)
            if self._animation_running:
                self.root.after(33, self._animate)
                
        except Exception as e:
            self.logger.error("Error animación: %s", e)
            if self._animation_running:
                self.root.after(33, self._animate)
    
    def _run_gui(self):
        """Esperar a que el hilo GUI termine."""
        if self.gui_thread:
            self.gui_thread.join()
    
    def _on_gui_close(self):
        """Manejar cierre de ventana GUI."""
        self.logger.info("GUI cerrado por usuario")
        self.stop()
        if hasattr(self, 'root'):
            self._animation_running = False
            self.root.quit()
            self.root.destroy()
    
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
        """Detener Jarvis."""
        if not self.running:
            return
        
        self.logger.info("Deteniendo Jarvis...")
        self.running = False
        self._animation_running = False
        
        if self.audio_processor:
            self.audio_processor.stop_listening()
        
        self.tts.stop()
        self.tts.speak("Jarvis desactivado. ¡Hasta luego!", blocking=True)
        
        # Cerrar GUI
        if hasattr(self, 'root'):
            try:
                self.root.after(0, lambda: (self.root.quit(), self.root.destroy()))
            except:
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
        self.tts.speak("¿Sí?")
        # Resetear animación after 1 segundo
        threading.Timer(1.0, lambda: self._update_gui_state(wake_active=False)).start()
    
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