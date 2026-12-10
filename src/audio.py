"""
Módulo de captura de audio y detección de palabra de activación.
"""
import speech_recognition as sr
import threading
import queue
import time
import logging
import audioop
from typing import Callable
from dataclasses import dataclass

from .config import load_config


@dataclass
class AudioConfig:
    """Configuración de audio para el procesamiento."""
    wake_word: str
    sensitivity: float
    sample_rate: int
    chunk_size: int
    language: str


@dataclass
class AudioLevel:
    """Representa el nivel actual de audio para visualización."""
    rms: float
    timestamp: float


class AudioProcessor:
    """Procesa la captura de audio, detección de palabra de activación y reconocimiento de voz."""

    def __init__(self, config: AudioConfig, on_wake_word: Callable[[], None],
                 on_command: Callable[[str], None],
                 on_audio_level: Callable[[AudioLevel], None] = None,
                 is_busy: Callable[[], bool] = None):
        """Inicializar el procesador de audio.

        Args:
            config: Configuración de audio
            on_wake_word: Callback cuando se detecta la palabra de activación
            on_command: Callback cuando se reconoce un comando después de la palabra de activación
            on_audio_level: Callback opcional para actualizar el nivel de audio (para visualización GUI)
            is_busy: Callback opcional; si devuelve True se ignora el audio capturado
        """
        self.config = config
        self.on_wake_word = on_wake_word
        self.on_command = on_command
        self.on_audio_level = on_audio_level
        self.is_busy = is_busy or (lambda: False)
        self.recognizer = sr.Recognizer()
        self.recognizer.dynamic_energy_threshold = True
        self.microphone = sr.Microphone(sample_rate=config.sample_rate, chunk_size=config.chunk_size)
        self.is_listening = False
        self.wake_word_detected = False
        self.audio_queue = queue.Queue(maxsize=3)
        self.logger = logging.getLogger(__name__)
        self._last_audio_level = 0.0
        self._wake_word_cooldown_until = 0.0  # Timestamp hasta el que ignorar audio tras wake word
        self._force_listen = False  # Flag para escucha forzada (hotkey)

        # Ajustar para ruido ambiental
        with self.microphone as source:
            self.recognizer.adjust_for_ambient_noise(source, duration=1)
        # Evitar umbrales excesivamente altos (p. ej. si calibró mientras sonaba TTS)
        if self.recognizer.energy_threshold > 800:
            self.recognizer.energy_threshold = 800
        self.recognizer.pause_threshold = 0.6
        self.recognizer.non_speaking_duration = 0.4
        # Evitar bloqueos largos si la red/Google tarda (timeout de operación)
        self.recognizer.operation_timeout = 8
        self.logger.info("Audio calibrado (umbral energía: %.0f)", self.recognizer.energy_threshold)

    def start_listening(self):
        """Iniciar el hilo de escucha en segundo plano."""
        self.is_listening = True
        self.listen_thread = threading.Thread(target=self._listen_loop, daemon=True)
        self.listen_thread.start()
        self.process_thread = threading.Thread(target=self._process_loop, daemon=True)
        self.process_thread.start()
        self.logger.info("Inicio de escucha de palabra de activación: '%s'", self.config.wake_word)

    def stop_listening(self):
        """Detener el hilo de escucha."""
        self.is_listening = False
        try:
            self.audio_queue.put_nowait(None)
        except queue.Full:
            pass
        if hasattr(self, 'listen_thread'):
            self.listen_thread.join(timeout=2)
        if hasattr(self, 'process_thread'):
            self.process_thread.join(timeout=2)
        self.logger.info("Detención de escucha")

    def _listen_loop(self):
        """Bucle principal de escucha: mantiene el micrófono abierto y encola audio."""
        try:
            with self.microphone as source:
                while self.is_listening:
                    try:
                        audio = self.recognizer.listen(source, timeout=2, phrase_time_limit=8)
                    except sr.WaitTimeoutError:
                        # Emitir nivel de silencio durante timeout
                        if self.on_audio_level:
                            self.on_audio_level(AudioLevel(rms=0.0, timestamp=time.time()))
                        continue

                    # Calcular nivel de audio para visualización
                    self._calculate_audio_level(audio)

                    # Ignorar lo capturado mientras Jarvis habla (evita bucles)
                    try:
                        if self.is_busy():
                            self.logger.info("Audio ignorado: Jarvis está hablando")
                            continue
                    except Exception:
                        pass

                    # Ignorar audio durante cooldown post-wake-word (1.5s)
                    if time.time() < self._wake_word_cooldown_until:
                        continue

                    # Encolar para procesamiento secuencial (evita reconocimientos solapados)
                    try:
                        self.audio_queue.put_nowait(audio)
                    except queue.Full:
                        try:
                            self.audio_queue.get_nowait()
                        except queue.Empty:
                            pass
                        try:
                            self.audio_queue.put_nowait(audio)
                        except queue.Full:
                            pass
        except Exception as e:
            self.logger.error("Error en bucle de escucha: %s", e)

    def _process_loop(self):
        """Procesa el audio de uno en uno, sin solapar reconocimientos."""
        while self.is_listening:
            try:
                audio = self.audio_queue.get(timeout=0.2)
            except queue.Empty:
                continue

            if audio is None:
                break

            # Ignorar lo capturado mientras Jarvis habla (evita bucles)
            try:
                if self.is_busy():
                    continue
            except Exception:
                pass

            self._process_audio(audio)

    def _calculate_audio_level(self, audio: sr.AudioData):
        """Calcular el nivel RMS de audio para visualización.

        Args:
            audio: Datos de audio capturados
        """
        try:
            # Obtener datos de audio sin procesar
            raw_data = audio.get_raw_data()
            # Calcular RMS (Root Mean Square) - normalizado a rango 0-1
            rms_raw = audioop.rms(raw_data, 2)
            rms = rms_raw / 32768.0  # Audio de 16 bits
            self._last_audio_level = min(rms * 10, 1.0)  # Escalar y limitar

            # Registrar TODO audio capturado, sea o no una instrucción
            try:
                duracion = len(raw_data) / (audio.sample_width * audio.sample_rate)
            except Exception:
                duracion = 0.0
            self.logger.debug("Audio capturado: %.1f s, nivel RMS %d", duracion, rms_raw)

            # Emitir nivel de audio para GUI
            if self.on_audio_level:
                self.on_audio_level(AudioLevel(rms=self._last_audio_level, timestamp=time.time()))
        except Exception:
            pass

    def _find_wake_word(self, text: str):
        """Devuelve la variante de la palabra de activación encontrada, o None."""
        variantes = list(dict.fromkeys([
            self.config.wake_word.lower(),
            'jarvis', 'yarvis', 'jarbis', 'javis', 'jarvi',
            'harvis', 'jarvy', 'yarbis', 'jarvez',
            'jarv', 'jarvi', 'jarvito', 'jarvita', 'javis', 'jarvez',
            'yarvi', 'harvi', 'garvis', 'karvis', 'tarvis',
            'jar', 'jrv', 'jav', 'harv', 'yarv',
        ]))
        for variante in variantes:
            if variante and variante in text:
                return variante
        return None

    def _process_audio(self, audio: sr.AudioData):
        """Procesar el audio capturado en busca de palabra de activación o comando."""
        # Verificar cooldown post-wake-word (1.5s para que termine eco TTS)
        if time.time() < self._wake_word_cooldown_until:
            self.logger.debug("Ignorando audio en cooldown post-wake-word")
            return

        try:
            text = self.recognizer.recognize_google(audio, language=self.config.language).lower()
            self.logger.info("Reconocido: %s", text)

            # Modo escucha forzada (hotkey Right Ctrl) - tratar audio directo como comando
            if self._force_listen:
                self._force_listen = False
                self.logger.info("Procesando comando forzado (hotkey): %s", text)
                if text.strip():
                    self.on_command(text)
                return

            if not self.wake_word_detected:
                # Verificar palabra de activación (incluye variantes de reconocimiento)
                wake = self._find_wake_word(text)
                if wake:
                    self.wake_word_detected = True
                    self.logger.info("Palabra de activación detectada!")
                    self.on_wake_word()
                    # Cooldown 1.5s tras detectar wake word para evitar captar eco TTS
                    self._wake_word_cooldown_until = time.time() + 1.5
                    # Si la misma frase trae el comando, procesarlo de inmediato
                    resto = text.split(wake, 1)[1].strip()
                    if resto:
                        self.wake_word_detected = False
                        self.on_command(resto)
            else:
                # Procesar comando después de palabra de activación
                self.wake_word_detected = False
                if text.strip():
                    self.on_command(text)

        except sr.UnknownValueError:
            # Se capturó voz pero Google no la entendió
            try:
                raw = audio.get_raw_data()
                rms = audioop.rms(raw, 2)
            except Exception:
                rms = 0
            self.logger.info("Voz capturada pero no entendida (RMS %d)", rms)
        except sr.RequestError as e:
            self.logger.error("Error en reconocimiento de speech: %s", e)
        except Exception as e:
            self.logger.error("Error procesando audio: %s", e)

    def force_listen(self):
        """Fuerza la escucha del próximo audio como comando (bypass wake word).
        Usado por hotkey Right Ctrl.
        """
        if self.is_listening and not self.wake_word_detected:
            self._force_listen = True
            self.logger.info("Modo escucha forzada activado (hotkey)")
            # Simular wake word para UI pero sin respuesta hablada
            self.on_wake_word()

    def _reset_force_listen(self):
        """Resetea el flag de escucha forzada."""
        self._force_listen = False


def create_audio_processor(on_wake_word: Callable[[], None],
                          on_command: Callable[[str], None],
                          on_audio_level: Callable[[AudioLevel], None] = None,
                          is_busy: Callable[[], bool] = None) -> AudioProcessor:
    """Función factory para crear AudioProcessor desde config."""
    config_data = load_config()
    audio_config = AudioConfig(
        wake_word=config_data['audio']['wake_word'],
        sensitivity=config_data['audio']['sensitivity'],
        sample_rate=config_data['audio']['sample_rate'],
        chunk_size=config_data['audio']['chunk_size'],
        language=config_data['audio']['language']
    )
    return AudioProcessor(audio_config, on_wake_word, on_command, on_audio_level, is_busy)