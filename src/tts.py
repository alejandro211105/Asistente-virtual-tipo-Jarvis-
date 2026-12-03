"""
Módulo de text-to-speech.
"""
import pyttsx3
import threading
import queue
import logging
from typing import Optional

from .config import load_config


class TTS:
    """Motor de text-to-speech envolvente."""
    
    def __init__(self):
        self.config = load_config()
        self.tts_config = self.config.get('tts', {})
        self.engine = None
        self.speech_queue = queue.Queue()
        self.is_speaking = False
        self.logger = logging.getLogger(__name__)
        self._init_engine()
    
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
            True si encolado/ hablado exitosamente
        """
        if not self.engine:
            self.logger.warning("Motor TTS no disponible")
            return False
        
        if blocking:
            self._speak_blocking(text)
        else:
            self.speech_queue.put(text)
            if not self.is_speaking:
                self._start_speech_thread()
        
        return True
    
    def _speak_blocking(self, text: str):
        """Hablar texto y esperar completación."""
        try:
            self.engine.say(text)
            self.engine.runAndWait()
        except Exception as e:
            self.logger.error("Error TTS: %s", e)
    
    def _start_speech_thread(self):
        """Iniciar hilo background para habla."""
        self.is_speaking = True
        thread = threading.Thread(target=self._speech_loop, daemon=True)
        thread.start()
    
    def _speech_loop(self):
        """Procesar cola de speech."""
        while not self.speech_queue.empty():
            try:
                text = self.speech_queue.get(timeout=0.1)
                self.engine.say(text)
                self.engine.runAndWait()
            except queue.Empty:
                break
            except Exception as e:
                self.logger.error("Error en hilo speech: %s", e)
        
        self.is_speaking = False
    
    def stop(self):
        """Detener habla actual."""
        if self.engine:
            self.engine.stop()
            # Limpiar cola
            while not self.speech_queue.empty():
                try:
                    self.speich_queue.get_nowait()
                except Exception:
                    break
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
        
        # Guardar voz actual
        current_voice = self.engine.getProperty('voice')
        
        # Buscar y configurar voz masculina
        male_index, male_voice_id = self.find_male_voice()
        if male_voice_id:
            self.engine.setProperty('voice', male_voice_id)
        
        # Hablar
        result = self.speak(text, blocking)
        
        # Restaurar voz original
        if current_voice:
            self.engine.setProperty('voice', current_voice)
        
        return result


def create_tts() -> TTS:
    """Función factory para crear TTS."""
    return TTS()