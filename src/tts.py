"""
Text-to-speech module.
"""
import pyttsx3
import threading
import queue
import logging
from typing import Optional

from .config import load_config


class TTS:
    """Text-to-speech engine wrapper."""
    
    def __init__(self):
        self.config = load_config()
        self.tts_config = self.config.get('tts', {})
        self.engine = None
        self.speech_queue = queue.Queue()
        self.is_speaking = False
        self.logger = logging.getLogger(__name__)
        self._init_engine()
    
    def _init_engine(self):
        """Initialize the TTS engine."""
        try:
            self.engine = pyttsx3.init()
            
            # Set properties
            rate = self.tts_config.get('rate', 180)
            volume = self.tts_config.get('volume', 0.9)
            voice_index = self.tts_config.get('voice_index', 0)
            
            self.engine.setProperty('rate', rate)
            self.engine.setProperty('volume', volume)
            
            # Set voice
            voices = self.engine.getProperty('voices')
            if voices and 0 <= voice_index < len(voices):
                self.engine.setProperty('voice', voices[voice_index].id)
                self.logger.info("Voice set to: %s", voices[voice_index].name)
            
            self.logger.info("TTS engine initialized (rate=%d, volume=%.1f)", rate, volume)
            
        except Exception as e:
            self.logger.error("Failed to initialize TTS: %s", e)
            self.engine = None
    
    def speak(self, text: str, blocking: bool = False) -> bool:
        """
        Speak text.
        
        Args:
            text: Text to speak
            blocking: If True, wait until finished
            
        Returns:
            True if queued/spoken successfully
        """
        if not self.engine:
            self.logger.warning("TTS engine not available")
            return False
        
        if blocking:
            self._speak_blocking(text)
        else:
            self.speech_queue.put(text)
            if not self.is_speaking:
                self._start_speech_thread()
        
        return True
    
    def _speak_blocking(self, text: str):
        """Speak text and wait for completion."""
        try:
            self.engine.say(text)
            self.engine.runAndWait()
        except Exception as e:
            self.logger.error("TTS error: %s", e)
    
    def _start_speech_thread(self):
        """Start background speech thread."""
        self.is_speaking = True
        thread = threading.Thread(target=self._speech_loop, daemon=True)
        thread.start()
    
    def _speech_loop(self):
        """Process speech queue."""
        while not self.speech_queue.empty():
            try:
                text = self.speech_queue.get(timeout=0.1)
                self.engine.say(text)
                self.engine.runAndWait()
            except queue.Empty:
                break
            except Exception as e:
                self.logger.error("Speech loop error: %s", e)
        
        self.is_speaking = False
    
    def stop(self):
        """Stop current speech."""
        if self.engine:
            self.engine.stop()
            # Clear queue
            while not self.speech_queue.empty():
                try:
                    self.speech_queue.get_nowait()
                except queue.Empty:
                    break
            self.is_speaking = False
    
    def set_rate(self, rate: int):
        """Set speech rate."""
        if self.engine:
            self.engine.setProperty('rate', rate)
    
    def set_volume(self, volume: float):
        """Set speech volume (0.0 to 1.0)."""
        if self.engine:
            self.engine.setProperty('volume', max(0.0, min(1.0, volume)))
    
    def list_voices(self):
        """List available voices."""
        if self.engine:
            voices = self.engine.getProperty('voices')
            for i, voice in enumerate(voices):
                self.logger.info("Voice %d: %s (%s)", i, voice.name, voice.id)
            return voices
        return []
    
    def find_male_voice(self):
        """Find a male voice if available."""
        if self.engine:
            voices = self.engine.getProperty('voices')
            for i, voice in enumerate(voices):
                # Check for male voice indicators
                name_lower = voice.name.lower()
                if any(keyword in name_lower for keyword in ['male', 'hombre', 'david', 'mark', 'richard', 'george']):
                    return i, voice.id
            # Fallback: return first voice
            if voices:
                return 0, voices[0].id
        return None, None
    
    def speak_male(self, text: str, blocking: bool = False) -> bool:
        """Speak with male voice (for confirmations)."""
        if not self.engine:
            return False
        
        # Save current voice
        current_voice = self.engine.getProperty('voice')
        
        # Find and set male voice
        male_index, male_voice_id = self.find_male_voice()
        if male_voice_id:
            self.engine.setProperty('voice', male_voice_id)
        
        # Speak
        result = self.speak(text, blocking)
        
        # Restore original voice
        if current_voice:
            self.engine.setProperty('voice', current_voice)
        
        return result


def create_tts() -> TTS:
    """Factory function to create TTS."""
    return TTS()