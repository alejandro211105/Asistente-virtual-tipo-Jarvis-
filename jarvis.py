#!/usr/bin/env python3
"""
Jarvis - Personal Voice Assistant
Main entry point.
"""
import sys
import os
import logging
import signal
import time
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent / "src"))

from src.config import load_config
from src.audio import create_audio_processor
from src.commands import create_parser, create_executor
from src.tts import create_tts


class Jarvis:
    """Main Jarvis assistant class."""
    
    def __init__(self):
        self.config = load_config()
        self._setup_logging()
        self.logger = logging.getLogger(__name__)
        
        # Initialize components
        self.tts = create_tts()
        self.parser = create_parser()
        self.executor = create_executor()
        
        # State
        self.running = False
        self.audio_processor = None
        
        # Setup signal handlers
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)
    
    def _setup_logging(self):
        """Configure logging."""
        log_config = self.config.get('logging', {})
        level = getattr(logging, log_config.get('level', 'INFO'))
        
        # Console handler
        console_handler = logging.StreamHandler()
        console_handler.setLevel(level)
        console_format = logging.Formatter(
            '%(asctime)s | %(levelname)-8s | %(name)s | %(message)s',
            datefmt='%H:%M:%S'
        )
        console_handler.setFormatter(console_format)
        
        # File handler
        log_file = log_config.get('file', 'jarvis.log')
        file_handler = logging.FileHandler(log_file, encoding='utf-8')
        file_handler.setLevel(level)
        file_format = logging.Formatter(
            '%(asctime)s | %(levelname)-8s | %(name)s | %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        file_handler.setFormatter(file_format)
        
        # Root logger
        root_logger = logging.getLogger()
        root_logger.setLevel(level)
        root_logger.addHandler(console_handler)
        root_logger.addHandler(file_handler)
        
        # Reduce noise from some libraries
        logging.getLogger('speech_recognition').setLevel(logging.WARNING)
        logging.getLogger('urllib3').setLevel(logging.WARNING)
    
    def _signal_handler(self, signum, frame):
        """Handle shutdown signals."""
        self.logger.info("Received signal %d, shutting down...", signum)
        self.stop()
    
    def start(self):
        """Start Jarvis."""
        self.logger.info("=" * 50)
        self.logger.info("Starting Jarvis...")
        self.logger.info("Wake word: '%s'", self.config['audio']['wake_word'])
        self.logger.info("Language: %s", self.config['audio']['language'])
        self.logger.info("=" * 50)
        
        self.running = True
        
        # Speak startup message
        wake_word = self.config['audio']['wake_word'].capitalize()
        self.tts.speak(f"{wake_word} activado. Di {wake_word} seguido de tu comando.")
        
        # Create and start audio processor
        self.audio_processor = create_audio_processor(
            on_wake_word=self._on_wake_word,
            on_command=self._on_command
        )
        self.audio_processor.start_listening()
        
        self.logger.info("Jarvis is listening... Say '%s' to activate.", wake_word)
        
        # Main loop
        try:
            while self.running:
                time.sleep(0.1)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()
    
    def stop(self):
        """Stop Jarvis."""
        if not self.running:
            return
        
        self.logger.info("Stopping Jarvis...")
        self.running = False
        
        if self.audio_processor:
            self.audio_processor.stop_listening()
        
        self.tts.stop()
        self.tts.speak("Jarvis desactivado. ¡Hasta luego!", blocking=True)
        
        self.logger.info("Jarvis stopped.")
    
    def _on_wake_word(self):
        """Callback when wake word is detected."""
        self.logger.info("Wake word detected!")
        # Play a sound or speak acknowledgment
        self.tts.speak("¿Sí?")
    
    def _on_command(self, text: str):
        """Callback when a command is recognized after wake word."""
        self.logger.info("Command received: %s", text)
        
        # Parse command
        parsed = self.parser.parse(text)
        if not parsed:
            self.tts.speak("No entendí el comando. Inténtalo de nuevo.")
            return
        
        # Execute command
        success, message = self.executor.execute(parsed)
        
        # Speak result
        if success:
            self.tts.speak(message)
        else:
            self.tts.speak(f"Lo siento, {message.lower()}")


def main():
    """Main entry point."""
    # Change to script directory
    os.chdir(Path(__file__).parent)
    
    jarvis = Jarvis()
    jarvis.start()


if __name__ == "__main__":
    main()