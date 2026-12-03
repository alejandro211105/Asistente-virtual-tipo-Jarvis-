"""
Módulo de text-to-speech.
"""
import pyttsx3
import threading
import queue
import logging
import time
from typing import Optional

from .config import load_config


class TTS:
    """Motor de text-to-speech envolvente con un único hilo de salida."""
    
    def __init__(self):
        self.config = load_config()
        self.tts_config = self.config.get('tts', {})
        self.engine = None
        self.speech_queue = queue.Queue()
        self.is_speaking = False
        self.logger = logging.getLogger(__name__)
        self._lock = threading.Lock()          # Serializa el uso del motor
        self._running = True
        self._speaking_since = 0.0
        self._init_engine()
        self._worker = threading.Thread(target=self._speech_loop, daemon=True)
        self._worker.start()
    
    def _init_engine(self):
        """Inicializar el motor TTS."""
        try:
            self.engine = pyttsx3.init()
            
            # Configurar propiedades
            rate = self.tts_config.get('rate', 180)
            volume = self.tts_config.get('volume', 0.9)
            voice_index = self.tts_config.get('voice_index', 0)
            
            self.engine.setProperty('rate', rate)
            self.engine.setProperty('volume', volume)
            
            # Configurar voz
            voices = self.engine.getProperty('voices')
            if voices and 0 <= voice_index < len(voices):
                self.engine.setProperty('voice', voices[voice_index].id)
                self.logger.info("Voz configurada: %s", voices[voice_index].name)
            
            self.logger.info("Motor TTS inicializado (rate=%d, volume=%.1f)", rate, volume)
            
        except Exception as e:
            self.logger.error("Falló la inicialización TTS: %s", e)
            self.engine = None
    
    def speak(self, text: str, blocking: bool = False) -> bool:
        """Hablar texto.
        
        Args:
            text: Texto a hablar
            blocking: Si True, esperar hasta terminar
            
        Returns:
            True si encolado/hablado exitosamente
        """
        if not self.engine:
            self.logger.warning("Motor TTS no disponible")
            return False
        
        if blocking:
            self._speak_blocking(text)
        else:
            self.speech_queue.put(text)
        
        return True
    
    def is_busy(self) -> bool:
        """Indica si Jarvis está hablando (con protección ante bloqueos del motor)."""
        return self.is_speaking and (time.time() - self._speaking_since < 20)
    
    def _speak_blocking(self, text: str):
        """Hablar texto y esperar completación."""
        with self._lock:
            self.is_speaking = True
            self._speaking_since = time.time()
            try:
                self.engine.say(text)
                self.engine.runAndWait()
            except Exception as e:
                self.logger.error("Error TTS: %s", e)
            finally:
                self.is_speaking = False
    
    def _speech_loop(self):
        """Hilo único que procesa la cola de speech."""
        while self._running:
            try:
                text = self.speech_queue.get(timeout=0.2)
            except queue.Empty:
                continue
            
            if text is None:
                break
            
            with self._lock:
                self.is_speaking = True
                self._speaking_since = time.time()
                try:
                    self.engine.say(text)
                    self.engine.runAndWait()
                except Exception as e:
                    self.logger.error("Error en hilo speech: %s", e)
                finally:
                    self.is_speaking = False
    
    def stop(self):
        """Detener habla actual y vaciar la cola."""
        self._running = False
        if self.engine:
            try:
                self.engine.stop()
            except Exception:
                pass
            while not self.speech_queue.empty():
                try:
                    self.speech_queue.get_nowait()
                except Exception:
                    break
            self.speech_queue.put(None)
            self.is_speaking = False
    
    def set_rate(self, rate: int):
        """Configurar velocidad de habla."""
        if self.engine:
            self.engine.setProperty('rate', rate)
    
    def set_volume(self, volume: float):
        """Configurar volumen de habla (0.0 a 1.0)."""
        if self.engine:
            self.engine.setProperty('volume', max(0.0, min(1.0, volume)))
    
    def list_voices(self):
        """Listar voces disponibles."""
        if self.engine:
            voices = self.engine.getProperty('voices')
            for i, voice in enumerate(voices):
                self.logger.info("Voz %d: %s (%s)", i, voice.name, voice.id)
            return voices
        return []
    
    def find_male_voice(self):
        """Buscar una voz masculina si está disponible."""
        if self.engine:
            voices = self.engine.getProperty('voices')
            for i, voice in enumerate(voices):
                # Verificar indicadores de voz masculina
                name_lower = voice.name.lower()
                if any(keyword in name_lower for keyword in ['male', 'hombre', 'david', 'mark', 'richard', 'george']):
                    return i, voice.id
            # Fallback: retornar primera voz
            if voices:
                return 0, voices[0].id
        return None, None
    
    def speak_male(self, text: str, blocking: bool = False) -> bool:
        """Hablar con voz masculina (para confirmaciones).
        
        Args:
            text: Texto a hablar
            blocking: Si True, esperar hasta terminar
            
        Returns:
            True si hablado exitosamente
        """
        if not self.engine:
            return False
        
        # Sin bloqueo: usar la cola normal
        if not blocking:
            return self.speak(text, blocking=False)
        
        # Con bloqueo: cambiar voz y hablar bajo el mismo candado
        with self._lock:
            current_voice = None
            self.is_speaking = True
            self._speaking_since = time.time()
            try:
                current_voice = self.engine.getProperty('voice')
                male_index, male_voice_id = self.find_male_voice()
                if male_voice_id:
                    self.engine.setProperty('voice', male_voice_id)
                
                self.engine.say(text)
                self.engine.runAndWait()
            except Exception as e:
                self.logger.error("Error TTS: %s", e)
            finally:
                if current_voice:
                    try:
                        self.engine.setProperty('voice', current_voice)
                    except Exception:
                        pass
                self.is_speaking = False
        
        return True


def create_tts() -> TTS:
    """Función factory para crear TTS."""
    return TTS()
