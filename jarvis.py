#!/usr/bin/env python3
"""
Jarvis - Personal Voice Assistant
Main entry point with GUI.
"""
import sys
import os
import logging
import signal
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
    """Thread-safe state for GUI updates."""
    audio_level: float = 0.0
    status: str = "Escuchando..."  # Escuchando, Procesando, Hablando, Confirmación
    wake_word_active: bool = False


class Jarvis:
    """Main Jarvis assistant class."""
    
    def __init__(self):
        self.config = load_config()
        self._setup_logging()
        self.logger = logging.getLogger(__name__)
        
        # Initialize components
        self.tts = create_tts()
        self.parser = create_parser()
        self.executor = create_executor(
            tts_callback=self._tts_callback,
            shutdown_callback=self._shutdown_callback
        )
        
        # State
        self.running = False
        self.audio_processor = None
        self.gui_thread = None
        self.gui_state = GUIState()
        self.state_lock = threading.Lock()
        self._pending_confirmation = False
        self._confirmation_action = None
        
        # Setup signal handlers
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)
    
    def _setup_logging(self):
        """Configure logging - optimized for low resource usage."""
        log_config = self.config.get('logging', {})
        level = getattr(logging, log_config.get('level', 'WARNING'))  # Reduced to WARNING
        
        # Console handler only (no file for performance)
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
        root_logger.handlers = [console_handler]  # Replace handlers
        
        # Reduce noise from libraries
        logging.getLogger('speech_recognition').setLevel(logging.ERROR)
        logging.getLogger('urllib3').setLevel(logging.ERROR)
        logging.getLogger('pyttsx3').setLevel(logging.ERROR)
    
    def _signal_handler(self, signum, frame):
        """Handle shutdown signals."""
        self.logger.info("Received signal %d, shutting down...", signum)
        self.stop()
    
    def start(self):
        """Start Jarvis with GUI."""
        self.logger.info("=" * 50)
        self.logger.info("Starting Jarvis...")
        self.logger.info("Wake word: '%s'", self.config['audio']['wake_word'])
        self.logger.info("=" * 50)
        
        self.running = True
        
        # Start GUI in main thread (required for tkinter)
        self._start_gui()
        
        # Speak startup message
        wake_word = self.config['audio']['wake_word'].capitalize()
        self.tts.speak(f"{wake_word} activado. Di {wake_word} seguido de tu comando.")
        
        # Create and start audio processor with audio level callback
        self.audio_processor = create_audio_processor(
            on_wake_word=self._on_wake_word,
            on_command=self._on_command,
            on_audio_level=self._on_audio_level
        )
        self.audio_processor.start_listening()
        
        self.logger.info("Jarvis is listening... Say '%s' to activate.", wake_word)
        
        # GUI mainloop blocks here
        try:
            self._run_gui()
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()
    
    def _start_gui(self):
        """Initialize and start the GUI in a separate thread."""
        self.gui_thread = threading.Thread(target=self._gui_main, daemon=True)
        self.gui_thread.start()
        # Give GUI time to initialize
        time.sleep(0.5)
    
    def _gui_main(self):
        """Main GUI function - runs in separate thread."""
        try:
            import tkinter as tk
            from tkinter import ttk
            import math
            
            self.root = tk.Tk()
            self.root.title("Jarvis")
            self.root.geometry("400x400")
            self.root.resizable(False, False)
            self.root.configure(bg='#1a1a2e')
            self.root.attributes('-topmost', True)  # Stay on top
            
            # Center window
            self.root.update_idletasks()
            x = (self.root.winfo_screenwidth() // 2) - 200
            y = (self.root.winfo_screenheight() // 2) - 200
            self.root.geometry(f'400x400+{x}+{y}')
            
            # Canvas for visualization
            self.canvas = tk.Canvas(
                self.root, 
                width=400, 
                height=350, 
                bg='#1a1a2e', 
                highlightthickness=0
            )
            self.canvas.pack(pady=10)
            
            # Status label
            self.status_var = tk.StringVar(value="Escuchando...")
            self.status_label = tk.Label(
                self.root,
                textvariable=self.status_var,
                font=('Segoe UI', 12),
                fg='#00d4ff',
                bg='#1a1a2e'
            )
            self.status_label.pack(pady=(0, 10))
            
            # Animation variables
            self._animation_running = True
            self._wave_phase = 0
            self._base_radius = 80
            self._max_wave_radius = 40
            self._num_waves = 5
            
            # Start animation loop
            self._animate()
            
            # Handle window close
            self.root.protocol("WM_DELETE_WINDOW", self._on_gui_close)
            
            # Start tkinter mainloop
            self.root.mainloop()
            
        except Exception as e:
            self.logger.error("GUI error: %s", e)
    
    def _animate(self):
        """Animation loop for the audio visualization."""
        if not self._animation_running or not hasattr(self, 'canvas'):
            return
        
        try:
            # Get current state thread-safely
            with self.state_lock:
                audio_level = self.gui_state.audio_level
                status = self.gui_state.status
                wake_active = self.gui_state.wake_word_active
            
            # Update status label
            if hasattr(self, 'status_var'):
                self.status_var.set(status)
            
            # Clear canvas
            self.canvas.delete("all")
            
            center_x, center_y = 200, 175
            
            # Color based on state
            if wake_active:
                base_color = '#ff6b6b'  # Red when wake word detected
                wave_color = '#ff4444'
            elif self._pending_confirmation:
                base_color = '#ffaa00'  # Orange for confirmation
                wave_color = '#ff8800'
            elif status == "Hablando":
                base_color = '#00ff88'  # Green when speaking
                wave_color = '#00cc66'
            else:
                base_color = '#00d4ff'  # Blue default
                wave_color = '#0099cc'
            
            # Draw waves based on audio level
            self._wave_phase += 0.15
            
            for i in range(self._num_waves):
                # Calculate wave radius with phase offset
                wave_offset = (i / self._num_waves) * 2 * math.pi
                radius = self._base_radius + math.sin(self._wave_phase + wave_offset) * self._max_wave_radius * max(audio_level, 0.1)
                
                # Audio level affects wave amplitude
                if audio_level > 0.05:
                    radius += audio_level * self._max_wave_radius * 2
                
                # Alpha/fade effect for outer waves
                alpha_factor = 1.0 - (i / self._num_waves) * 0.7
                
                # Draw wave circle
                color_intensity = int(255 * alpha_factor * 0.5 + 50)
                wave_hex = f'#{color_intensity:02x}{color_intensity//3:02x}{color_intensity//2:02x}'
                
                self.canvas.create_oval(
                    center_x - radius, center_y - radius,
                    center_x + radius, center_y + radius,
                    outline=wave_hex if i % 2 == 0 else wave_color,
                    width=2 if i == 0 else 1,
                    dash=(4, 4) if i > 0 else None
                )
            
            # Draw center circle
            inner_radius = self._base_radius // 2
            if audio_level > 0.1:
                inner_radius += int(audio_level * 20)
            
            # Pulsing center
            pulse = math.sin(self._wave_phase * 2) * 5
            inner_radius += int(pulse)
            
            self.canvas.create_oval(
                center_x - inner_radius, center_y - inner_radius,
                center_x + inner_radius, center_y + inner_radius,
                fill=base_color,
                outline='#ffffff',
                width=3
            )
            
            # Draw "J" in center
            self.canvas.create_text(
                center_x, center_y,
                text="J",
                font=('Segoe UI', 48, 'bold'),
                fill='#1a1a2e'
            )
            
            # Schedule next frame (~30 FPS for low CPU)
            if self._animation_running:
                self.root.after(33, self._animate)
                
        except Exception as e:
            self.logger.error("Animation error: %s", e)
            if self._animation_running:
                self.root.after(33, self._animate)
    
    def _run_gui(self):
        """Wait for GUI thread to finish."""
        if self.gui_thread:
            self.gui_thread.join()
    
    def _on_gui_close(self):
        """Handle GUI window close."""
        self.logger.info("GUI closed by user")
        self.stop()
        if hasattr(self, 'root'):
            self._animation_running = False
            self.root.quit()
            self.root.destroy()
    
    def _on_audio_level(self, level: AudioLevel):
        """Callback for audio level updates from audio processor."""
        with self.state_lock:
            self.gui_state.audio_level = level.rms
    
    def _update_gui_state(self, status: str = None, wake_active: bool = None):
        """Thread-safe GUI state update."""
        with self.state_lock:
            if status is not None:
                self.gui_state.status = status
            if wake_active is not None:
                self.gui_state.wake_word_active = wake_active
    
    def stop(self):
        """Stop Jarvis."""
        if not self.running:
            return
        
        self.logger.info("Stopping Jarvis...")
        self.running = False
        self._animation_running = False
        
        if self.audio_processor:
            self.audio_processor.stop_listening()
        
        self.tts.stop()
        self.tts.speak("Jarvis desactivado. ¡Hasta luego!", blocking=True)
        
        # Close GUI
        if hasattr(self, 'root'):
            try:
                self.root.after(0, lambda: (self.root.quit(), self.root.destroy()))
            except:
                pass
        
        self.logger.info("Jarvis stopped.")
    
    def _shutdown_callback(self):
        """Callback for self-shutdown command."""
        self.logger.info("Self-shutdown requested")
        self.stop()
    
    def _tts_callback(self, text: str):
        """Callback for TTS with male voice (confirmations)."""
        self._update_gui_state(status="Hablando")
        self.tts.speak_male(text, blocking=True)
        self._update_gui_state(status="Escuchando...")
    
    def _on_wake_word(self):
        """Callback when wake word is detected."""
        self.logger.info("Wake word detected!")
        self._update_gui_state(status="¡Jarvis activado!", wake_active=True)
        self.tts.speak("¿Sí?")
        # Reset wake animation after 1 second
        threading.Timer(1.0, lambda: self._update_gui_state(wake_active=False)).start()
    
    def _on_command(self, text: str):
        """Callback when a command is recognized after wake word."""
        self.logger.info("Command received: %s", text)
        self._update_gui_state(status="Procesando...")
        
        # Parse command
        parsed = self.parser.parse(text)
        if not parsed:
            self.tts.speak("No entendí el comando. Inténtalo de nuevo.")
            self._update_gui_state(status="Escuchando...")
            return
        
        # Handle system confirmation if pending
        if self._pending_confirmation and parsed.action in ('search', 'open', 'close', 'system'):
            # Treat as confirmation response
            confirmed = any(word in text.lower() for word in ['sí', 'si', 'sí', 'claro', 'ok', 'dale', 'afirmativo', 'confirmo'])
            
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
        
        # Execute command
        success, message = self.executor.execute(parsed)
        
        # Handle system confirmation request
        if parsed.action == 'system' and success and "¿Seguro" in message:
            self._pending_confirmation = True
            self._confirmation_action = parsed.target
            self._update_gui_state(status="Confirmación requerida")
            # TTS already called via callback in executor
        else:
            # Speak result
            self._update_gui_state(status="Hablando")
            if success:
                self.tts.speak(message)
            else:
                self.tts.speak(f"Lo siento, {message.lower()}")
            self._update_gui_state(status="Escuchando...")


def main():
    """Main entry point."""
    # Change to script directory
    os.chdir(Path(__file__).parent)
    
    jarvis = Jarvis()
    jarvis.start()


if __name__ == "__main__":
    main()