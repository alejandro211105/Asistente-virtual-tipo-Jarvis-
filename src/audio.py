"""
Audio capture and wake word detection module.
"""
import speech_recognition as sr
import threading
import queue
import time
import logging
import audioop
from typing import Optional, Callable
from dataclasses import dataclass

from .config import load_config


@dataclass
class AudioConfig:
    wake_word: str
    sensitivity: float
    sample_rate: int
    chunk_size: int
    language: str


@dataclass
class AudioLevel:
    """Represents current audio level for visualization."""
    rms: float
    timestamp: float


class AudioProcessor:
    """Handles audio capture, wake word detection, and speech recognition."""
    
    def __init__(self, config: AudioConfig, on_wake_word: Callable[[], None], 
                 on_command: Callable[[str], None],
                 on_audio_level: Callable[[AudioLevel], None] = None):
        self.config = config
        self.on_wake_word = on_wake_word
        self.on_command = on_command
        self.on_audio_level = on_audio_level
        self.recognizer = sr.Recognizer()
        self.microphone = sr.Microphone(sample_rate=config.sample_rate, chunk_size=config.chunk_size)
        self.is_listening = False
        self.wake_word_detected = False
        self.audio_queue = queue.Queue()
        self.logger = logging.getLogger(__name__)
        self._last_audio_level = 0.0
        
        # Adjust for ambient noise
        with self.microphone as source:
            self.recognizer.adjust_for_ambient_noise(source, duration=1)
            self.logger.info("Audio calibrated for ambient noise")
    
    def start_listening(self):
        """Start the background listening thread."""
        self.is_listening = True
        self.listen_thread = threading.Thread(target=self._listen_loop, daemon=True)
        self.listen_thread.start()
        self.logger.info("Started listening for wake word: '%s'", self.config.wake_word)
    
    def stop_listening(self):
        """Stop the background listening thread."""
        self.is_listening = False
        if hasattr(self, 'listen_thread'):
            self.listen_thread.join(timeout=2)
        self.logger.info("Stopped listening")
    
    def _listen_loop(self):
        """Main listening loop running in background thread."""
        while self.is_listening:
            try:
                with self.microphone as source:
                    audio = self.recognizer.listen(source, timeout=1, phrase_time_limit=5)
                
                # Calculate audio level for visualization
                self._calculate_audio_level(audio)
                
                # Process audio in background
                threading.Thread(
                    target=self._process_audio, 
                    args=(audio,), 
                    daemon=True
                ).start()
                
            except sr.WaitTimeoutError:
                # Emit silence level during timeout
                if self.on_audio_level:
                    self.on_audio_level(AudioLevel(rms=0.0, timestamp=time.time()))
                continue
            except Exception as e:
                self.logger.error("Error in listen loop: %s", e)
                time.sleep(0.5)
    
    def _calculate_audio_level(self, audio: sr.AudioData):
        """Calculate RMS audio level for visualization."""
        try:
            # Get raw audio data
            raw_data = audio.get_raw_data()
            # Calculate RMS (Root Mean Square) - normalized to 0-1 range
            rms = audioop.rms(raw_data, 2) / 32768.0  # 16-bit audio
            self._last_audio_level = min(rms * 10, 1.0)  # Scale and clamp
            
            # Emit audio level for GUI
            if self.on_audio_level:
                self.on_audio_level(AudioLevel(rms=self._last_audio_level, timestamp=time.time()))
        except Exception:
            pass
    
    def _process_audio(self, audio: sr.AudioData):
        """Process captured audio for wake word or command."""
        try:
            text = self.recognizer.recognize_google(audio, language=self.config.language).lower()
            self.logger.debug("Recognized: %s", text)
            
            if not self.wake_word_detected:
                # Check for wake word
                if self.config.wake_word.lower() in text:
                    self.wake_word_detected = True
                    self.logger.info("Wake word detected!")
                    self.on_wake_word()
            else:
                # Process command after wake word
                self.wake_word_detected = False
                if text.strip():
                    self.on_command(text)
                    
        except sr.UnknownValueError:
            pass  # Speech not understood
        except sr.RequestError as e:
            self.logger.error("Speech recognition error: %s", e)
        except Exception as e:
            self.logger.error("Error processing audio: %s", e)


def create_audio_processor(on_wake_word: Callable[[], None], 
                          on_command: Callable[[str], None]) -> AudioProcessor:
    """Factory function to create AudioProcessor from config."""
    config_data = load_config()
    audio_config = AudioConfig(
        wake_word=config_data['audio']['wake_word'],
        sensitivity=config_data['audio']['sensitivity'],
        sample_rate=config_data['audio']['sample_rate'],
        chunk_size=config_data['audio']['chunk_size'],
        language=config_data['audio']['language']
    )
    return AudioProcessor(audio_config, on_wake_word, on_command)