"""
Módulo de parsing y ejecución de comandos.
"""
import difflib
import re
import logging
import subprocess
import time
import unicodedata
from typing import Optional, Tuple, Callable
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError

from .config import load_config
from .apps import AppLauncher
from .web import WebSearch


# Umbral de coincidencia difusa pedido por el usuario (70 %).
_FUZZY_CUTOFF = 0.70

# Palabras de relleno que el reconocimiento de voz suele añadir.
_FILLER_WORDS = {
    'por', 'favor', 'porfavor', 'porfa', 'porfis', 'oye', 'eh',
    'el', 'la', 'los', 'las', 'un', 'una', 'unos', 'unas', 'mi',
    'de', 'del', 'al', 'a', 'que', 'me',
    'ahora', 'ya', 'rapido',
}

# Alias fonéticos, abreviaturas y nombres coloquiales de los programas.
_APP_ALIASES = {
    'brave': (
        'brave', 'bra', 'br', 'b', 'breiv', 'brav', 'brabe', 'breive',
        'navegador', 'buscador', 'browser', 'internet', 'web',
    ),
    'chrome': (
        'chrome', 'crom', 'cromo', 'crome', 'cromi', 'google chrome',
    ),
    'firefox': (
        'firefox', 'fire fox', 'fairefox', 'fayerfox', 'fierfox',
        'mozilla', 'mozilla firefox',
    ),
    'edge': ('edge', 'edg', 'microsoft edge', 'borde'),
    'vscode': (
        'vscode', 'vs code', 'visual studio code', 'visual studio',
        'visual', 'code', 'codigo', 'studio', 've ese code',
    ),
    'pycharm': ('pycharm', 'py charm', 'pai charm', 'pychar'),
    'opencode': ('opencode', 'open code'),
    'rust': ('rust', 'rustc'),
    'steam': ('steam', 'estim', 'estin'),
    'epic': ('epic', 'epic games', 'epik'),
    'battle_net': (
        'battle net', 'battle', 'batalla net', 'battle net launcher',
    ),
    'minecraft': ('minecraft', 'mine craft', 'maincraft', 'meincraft'),
    'curseforge': ('curseforge', 'curse forge', 'curso forge'),
    'discord': ('discord', 'discor', 'disco', 'disc', 'dis', 'di', 'discorde'),
    'notepad': (
        'notepad', 'nota pad', 'bloc de notas', 'block de notas',
        'bloc notas', 'bloc', 'notas',
    ),
    'calculator': ('calculator', 'calculadora', 'calc', 'calculador'),
    'cmd': ('cmd', 'consola', 'terminal', 'simbolo del sistema'),
    'powershell': ('powershell', 'power shell', 'powe shell', 'shell'),
    'explorer': (
        'explorer', 'explorador', 'explorador de archivos', 'archivos',
    ),
    'task_manager': (
        'task manager', 'administrador de tareas', 'taskmgr', 'tareas', 'admin',
    ),
}

# Variantes de "jarvis" para el cierre por voz.
_SELF_ALIASES = (
    'jarvis', 'jarvi', 'jarv', 'jar', 'ja', 'j',
    'yarvis', 'yarvi', 'harvis', 'jarbis', 'jr',
)


def _normalize(text: str) -> str:
    """Minúsculas, sin tildes, sin signos y sin palabras de relleno."""
    if not text:
        return ''
    decomposed = unicodedata.normalize('NFKD', text)
    without_accents = ''.join(
        char for char in decomposed if not unicodedata.combining(char)
    )
    cleaned = re.sub(r'[^a-z0-9]+', ' ', without_accents.lower())
    return ' '.join(
        word for word in cleaned.split() if word not in _FILLER_WORDS
    )


@dataclass
class ParsedCommand:
    """Estructura de comando parsed."""
    action: str           # open, search, youtube, close, system, self
    target: str           # nombre de app, query de búsqueda, etc.
    args: str = ""        # argumentos adicionales
    raw: str = ""         # texto original del comando


class CommandParser:
    """Parses natural language commands into structured actions."""

    def __init__(self):
        self.config = load_config()
        self.cmd_config = self.config.get('commands', {})
        self.logger = logging.getLogger(__name__)
        self.launcher = AppLauncher()
        # Verbos cortos para la lógica de "verbo pendiente" de jarvis.py
        self._short_verbs = {
            _normalize(verb)
            for verb in (
                self.cmd_config.get('open', [])
                + self.cmd_config.get('search', [])
                + self.cmd_config.get('close', [])
            )
        }
        # Palabras que son verbos: no deben tratarse como atajos de app.
        self._verb_words = set()
        for key in ('open', 'search', 'youtube', 'close', 'system', 'self'):
            for verb in self.cmd_config.get(key, []):
                self._verb_words.update(_normalize(verb).split())
        self._alias_index = self._build_alias_index()
        # Los alias de 1-2 letras solo valen por coincidencia exacta.
        self._fuzzy_aliases = [
            alias for alias in self._alias_index if len(alias) >= 3
        ]
        # Compile patterns for efficiency
        self.patterns = self._compile_patterns()

    def _compile_patterns(self) -> dict:
        """Compilar patrones regex para coincidencia de comandos."""
        patterns = {}

        # Patrones de abrir (target opcional)
        open_verbs = '|'.join(self.cmd_config.get('open', ['abre', 'abrir']))
        patterns['open'] = re.compile(
            rf'^\s*(?:{open_verbs})(?:\s+(.+?)(?:\s+y\s+entra\s+en\s+(.+))?)?\s*$',
            re.IGNORECASE
        )

        # Patrones de buscar (target opcional)
        search_verbs = '|'.join(self.cmd_config.get('search', ['busca', 'buscar']))
        patterns['search'] = re.compile(
            rf'^\s*(?:{search_verbs})(?:\s+(?:en\s+(\w+)\s+)?(.+))?\s*$',
            re.IGNORECASE
        )

        # Patrones de YouTube
        yt_verbs = '|'.join(self.cmd_config.get('youtube', ['youtube', 'yt']))
        patterns['youtube'] = re.compile(
            rf'^\s*(?:{yt_verbs})\s+(.+)\s*$',
            re.IGNORECASE
        )

        # Patrones de cerrar (target opcional)
        close_verbs = '|'.join(self.cmd_config.get('close', ['cierra', 'cerrar']))
        patterns['close'] = re.compile(
            rf'^\s*(?:{close_verbs})(?:\s+(.+))?\s*$',
            re.IGNORECASE
        )

        # Patrones de sistema (apagar, reiniciar - sin suspender)
        sys_verbs = '|'.join(self.cmd_config.get('system', ['apaga', 'reinicia']))
        patterns['system'] = re.compile(
            rf'^\s*(?:{sys_verbs})(?:\s+(?:(?:el|la)\s+)?(?:equipo|pc|computadora|computador|maquina))?\s*$',
            re.IGNORECASE
        )

        # Patrones de self (cerrar Jarvis)
        self_verbs = '|'.join(self.cmd_config.get('self', ['cierra jarvis', 'apaga jarvis', 'termina jarvis', 'desactiva jarvis']))
        patterns['self'] = re.compile(
            rf'^\s*(?:{self_verbs})\s*$',
            re.IGNORECASE
        )

        return patterns

    def _build_alias_index(self) -> dict:
        """Construir índice alias normalizado -> clave de app."""
        index = {}
        for app_key, aliases in _APP_ALIASES.items():
            for alias in aliases:
                normalized = _normalize(alias)
                if normalized:
                    index.setdefault(normalized, app_key)
        # Añadir automáticamente las apps nuevas de config.yaml.
        for app_key in self.config.get('apps', {}):
            normalized = _normalize(app_key.replace('_', ' '))
            if normalized:
                index.setdefault(normalized, app_key)
        return index

    def _match_app(self, argument: str) -> Tuple[Optional[str], float]:
        """Resolver el argumento de voz al programa más cercano."""
        normalized = _normalize(argument)
        if not normalized:
            return None, 0.0

        # 1. Coincidencia exacta con un alias.
        app_key = self._alias_index.get(normalized)
        if app_key:
            return app_key, 1.0

        # 2. Palabra cortada: "bre" -> "breiv", "vis" -> "visual".
        if len(normalized) >= 3:
            candidates = [
                (alias, app) for alias, app in self._alias_index.items()
                if alias.startswith(normalized)
            ]
            if candidates:
                alias, app = min(candidates, key=lambda item: len(item[0]))
                coverage = len(normalized) / len(alias)
                if coverage >= 0.5:
                    return app, coverage

        # 3. Coincidencia difusa con umbral del 70 %.
        matches = difflib.get_close_matches(
            normalized,
            self._fuzzy_aliases,
            n=1,
            cutoff=_FUZZY_CUTOFF,
        )
        if matches:
            alias = matches[0]
            score = difflib.SequenceMatcher(None, normalized, alias).ratio()
            return self._alias_index[alias], score

        return None, 0.0

    def _is_self_target(self, target: str) -> bool:
        """Detectar si el argumento se refiere a Jarvis (fuzzy >= 70 %)."""
        normalized = _normalize(target)
        if not normalized:
            return False
        if normalized in _SELF_ALIASES:
            return True
        return bool(difflib.get_close_matches(
            normalized, list(_SELF_ALIASES), n=1, cutoff=_FUZZY_CUTOFF
        ))

    def is_short_verb(self, text: str) -> bool:
        """Indica si el texto es un verbo sin destino (p. ej. "abre")."""
        return _normalize(text) in self._short_verbs

    def parse(self, text: str) -> Optional[ParsedCommand]:
        """Parsear texto natural en un comando estructurado.

        Args:
            text: Texto crudo (después de la palabra de activación)

        Returns:
            ParsedCommand o None si no reconocido
        """
        text = _normalize(text)
        self.logger.debug("Parseando comando: %s", text)
        if not text:
            return None

        # Atajo directo: alias exacto, o una sola palabra con fuzzy >= 70 %.
        if text not in self._verb_words:
            app_key, score = self._match_app(text)
            is_single_word = len(text.split()) == 1
            if app_key and (
                score >= 1.0
                or (is_single_word and (score >= _FUZZY_CUTOFF or len(text) <= 3))
            ):
                action = 'close' if self.launcher.is_running(app_key) else 'open'
                self.logger.info(
                    "Atajo directo: %s -> %s %s (%.0f%%)",
                    text, action, app_key, score * 100
                )
                return ParsedCommand(
                    action=action,
                    target=app_key,
                    raw=text
                )

        # Cerrar Jarvis con variantes fonéticas de cualquier verbo de self
        # ("apaga yarvis", "termina jarvi", "desactiva jarbis").
        for self_verb in self.cmd_config.get('self', []):
            verb_word = _normalize(self_verb).split()
            if not verb_word:
                continue
            verb_word = verb_word[0]
            if text.startswith(verb_word + ' '):
                target = text[len(verb_word):].strip()
                if self._is_self_target(target):
                    return ParsedCommand(
                        action='self',
                        target='close',
                        raw=text
                    )

        # Cerrar Jarvis (patrón exacto)
        match = self.patterns['self'].match(text)
        if match:
            return ParsedCommand(
                action='self',
                target='close',
                raw=text
            )

        # Abrir app (con destino opcional "y entra en ...")
        match = self.patterns['open'].match(text)
        if match:
            app = match.group(1).strip() if match.group(1) else ""
            destination = match.group(2).strip() if match.group(2) else ""
            resolved, score = self._match_app(app)
            if resolved:
                if resolved != app:
                    self.logger.info(
                        "App '%s' reconocida como '%s' (%.0f%% de coincidencia)",
                        app, resolved, score * 100
                    )
                app = resolved
            if not app and not destination:
                return None  # "abre" sin target
            return ParsedCommand(
                action='open',
                target=app,
                args=destination,
                raw=text
            )

        # Buscar en la web (el argumento es la consulta, no una app)
        match = self.patterns['search'].match(text)
        if match:
            engine = match.group(1).strip() if match.group(1) else None
            query = match.group(2).strip() if match.group(2) else ""
            if not query:
                return None  # "busca" sin query
            return ParsedCommand(
                action='search',
                target=query,
                args=engine or "",
                raw=text
            )

        # YouTube
        match = self.patterns['youtube'].match(text)
        if match:
            query = match.group(1).strip()
            return ParsedCommand(
                action='youtube',
                target=query,
                raw=text
            )

        # Cerrar app o Jarvis
        match = self.patterns['close'].match(text)
        if match:
            target = match.group(1).strip() if match.group(1) else ""
            if not target:
                return None  # "cierra" sin target
            if self._is_self_target(target):
                return ParsedCommand(
                    action='self',
                    target='close',
                    raw=text
                )
            resolved, score = self._match_app(target)
            if resolved:
                if resolved != target:
                    self.logger.info(
                        "App '%s' reconocida como '%s' (%.0f%% de coincidencia)",
                        target, resolved, score * 100
                    )
                target = resolved
            return ParsedCommand(
                action='close',
                target=target,
                raw=text
            )

        # Sistema (apagar/reiniciar)
        match = self.patterns['system'].match(text)
        if match:
            action = text.split()[0]  # apaga, reinicia
            return ParsedCommand(
                action='system',
                target=action,
                raw=text
            )

        self.logger.warning("Comando no reconocido: %s", text)
        return None


class CommandExecutor:
    """Ejecuta comandos parsed."""

    # Timeout en segundos para operaciones de apertura/búsqueda
    EXECUTION_TIMEOUT = 3.5

    def __init__(self, tts_callback: Callable[[str], None] = None, shutdown_callback: Callable[[], None] = None):
        self.launcher = AppLauncher()
        self.web = WebSearch()
        self.logger = logging.getLogger(__name__)
        self.tts_callback = tts_callback
        self.shutdown_callback = shutdown_callback
        self._pending_confirmation = None  # Para comando de sistema
        self._executor = ThreadPoolExecutor(max_workers=1)

    def execute(self, cmd: ParsedCommand) -> Tuple[bool, str]:
        """Ejecutar un comando parsed con timeout.

        Returns:
            Tupla de (éxito, mensaje)
        """
        self.logger.info("Ejecutando: %s -> %s", cmd.action, cmd.target)

        try:
            # Seleccionar método de ejecución
            if cmd.action == 'open':
                func = self._execute_open
            elif cmd.action == 'search':
                func = self._execute_search
            elif cmd.action == 'youtube':
                func = self._execute_youtube
            elif cmd.action == 'close':
                func = self._execute_close
            elif cmd.action == 'system':
                func = self._execute_system
            elif cmd.action == 'self':
                func = self._execute_self
            else:
                return False, f"Acción desconocida: {cmd.action}"

            # Sistema/self hablan y pueden tardar más que el timeout; el
            # timeout externo de jarvis.py sigue protegiendo el caso.
            if cmd.action in ('system', 'self'):
                return func(cmd)

            # Ejecutar con timeout
            future = self._executor.submit(func, cmd)
            try:
                return future.result(timeout=self.EXECUTION_TIMEOUT)
            except FuturesTimeoutError:
                self.logger.warning("Timeout (%ss) ejecutando %s -> %s", self.EXECUTION_TIMEOUT, cmd.action, cmd.target)
                return False, f"Tiempo agotado ({self.EXECUTION_TIMEOUT}s). Intenta de nuevo."

        except Exception as e:
            self.logger.error("Error ejecutando comando: %s", e)
            return False, f"Error: {str(e)}"

    def confirm_system_action(self, confirmed: bool) -> Tuple[bool, str]:
        """Manejar confirmación de usuario para acciones del sistema."""
        if not self._pending_confirmation:
            return False, "No hay acción pendiente de confirmación"

        action = self._pending_confirmation
        self._pending_confirmation = None

        if confirmed:
            return self._do_system_action(action)
        else:
            return True, "Acción cancelada"

    def _execute_open(self, cmd: ParsedCommand) -> Tuple[bool, str]:
        """Ejecutar comando de abrir."""
        app = cmd.target
        destination = cmd.args

        # Manejar patrón "abrir X y entrar en Y"
        if destination:
            # Primero abrir la app o traerla al frente
            if self.launcher.is_running(app):
                self.logger.info("App %s ya corriendo, trayendo al frente", app)
                self.launcher.bring_to_front(app)
                success = True
            else:
                success = self.launcher.launch(app)
            if not success:
                return False, f"No pude abrir {app}"

            # Luego navegar a destino (para navegadores)
            if destination and self._is_browser(app):
                # Esperar un poco a que el navegador arranque
                time.sleep(2)
                return self.web.search(destination), f"Abierto {app} y buscando {destination}"

            return True, f"Abierto {app}"

        # Abrir simple: si ya está corriendo, traer al frente
        if self.launcher.is_running(app):
            self.logger.info("App %s ya corriendo, trayendo al frente", app)
            self.launcher.bring_to_front(app)
            return True, f"{app} ya está abierto"

        # Si no está corriendo, lanzar
        success = self.launcher.launch(app)
        if success:
            return True, f"Abriendo {app}"

        # Fallback: usar búsqueda de Windows
        self.logger.info("App no encontrada en config, usando búsqueda de Windows: %s", app)
        success = self.launcher.launch_via_windows_search(app)
        if success:
            return True, f"Buscando y abriendo {app}..."
        return False, f"No pude abrir {app}. ¿Está instalado?"

    def _execute_search(self, cmd: ParsedCommand) -> Tuple[bool, str]:
        """Ejecutar comando de búsqueda - usa Brave por defecto."""
        query = cmd.target.lower().strip()
        engine = cmd.args if cmd.args else None

        # Caso especial: "busca youtube" -> abrir YouTube directamente
        if query in ('youtube', 'yt', 'you tube'):
            return self._execute_youtube(cmd)

        # Usar Brave por defecto
        if engine is None:
            engine = 'google'

        # Verificar si Brave ya está abierto
        if self.launcher.is_running('brave'):
            self.logger.info("Brave ya está abierto, abriendo nueva pestaña")
            success = self.web.search(cmd.target, engine)
        else:
            # Abrir Brave y buscar
            self.logger.info("Abriendo Brave para búsqueda")
            success = self.launcher.launch('brave')
            if success:
                time.sleep(1.5)  # Esperar a que Brave inicie
                success = self.web.search(cmd.target, engine)

        if success:
            engine_name = engine or "Google"
            return True, f"Buscando '{cmd.target}' en {engine_name}"
        return False, "Error al realizar la búsqueda"

    def _execute_youtube(self, cmd: ParsedCommand) -> Tuple[bool, str]:
        """Abrir YouTube directamente en escritorio - usa Brave por defecto."""
        # URL directa de YouTube Desktop
        youtube_url = "https://www.youtube.com/?app=desktop&hl=es"

        # Verificar si Brave ya está abierto
        if self.launcher.is_running('brave'):
            self.logger.info("Brave ya está abierto, abriendo YouTube Desktop")
            success = self.web.open_url(youtube_url)
        else:
            # Abrir Brave y abrir YouTube
            self.logger.info("Abriendo Brave para YouTube Desktop")
            success = self.launcher.launch('brave')
            if success:
                time.sleep(1.5)
                success = self.web.open_url(youtube_url)

        if success:
            return True, "Abriendo YouTube"
        return False, "Error al abrir YouTube"

    def _execute_close(self, cmd: ParsedCommand) -> Tuple[bool, str]:
        """Ejecutar comando de cerrar."""
        app = cmd.target
        success = self.launcher.close(app)
        if success:
            return True, f"Cerrando {app}"
        return False, f"No se encontró {app} en ejecución"

    def _execute_system(self, cmd: ParsedCommand) -> Tuple[bool, str]:
        """Ejecutar comando del sistema con confirmación de voz."""
        action = cmd.target

        # Mapear español a acción interna
        action_map = {
            'apaga': 'shutdown',
            'apagar': 'shutdown',
            'reinicia': 'restart',
            'reiniciar': 'restart',
        }

        internal_action = action_map.get(action)
        if not internal_action:
            return False, f"Comando de sistema desconocido: {action}"

        # Solicitar confirmación por voz
        action_text = "apagar el equipo" if internal_action == 'shutdown' else "reiniciar el equipo"
        confirmation_msg = f"¿Seguro que quieres {action_text}?"

        # Almacenar confirmación pendiente
        self._pending_confirmation = internal_action

        # Solicitar confirmación (voz masculina)
        if self.tts_callback:
            self.tts_callback(confirmation_msg)

        return True, confirmation_msg

    def _do_system_action(self, action: str) -> Tuple[bool, str]:
        """Ejecutar realmente la acción del sistema después de confirmación."""
        commands = {
            'shutdown': ['shutdown', '/s', '/t', '10'],
            'restart': ['shutdown', '/r', '/t', '10'],
        }

        if action in commands:
            try:
                subprocess.Popen(commands[action])
                action_text = "apagando" if action == 'shutdown' else "reiniciando"
                return True, f"{action_text.capitalize()} el equipo en 10 segundos"
            except Exception as e:
                return False, f"Error: {e}"

        return False, f"Acción de sistema desconocida: {action}"

    def _execute_self(self, cmd: ParsedCommand) -> Tuple[bool, str]:
        """Ejecutar comando self (cerrar Jarvis)."""
        if self.shutdown_callback:
            self.shutdown_callback()
        return True, "Cerrando Jarvis"

    def _is_browser(self, app_name: str) -> bool:
        """Verificar si la app es un navegador web."""
        browsers = ['brave', 'chrome', 'firefox', 'edge', 'navegador', 'browser']
        return any(b in app_name.lower() for b in browsers)


def create_parser() -> CommandParser:
    """Función factory para crear CommandParser."""
    return CommandParser()


def create_executor(tts_callback=None, shutdown_callback=None) -> CommandExecutor:
    """Función factory para crear CommandExecutor."""
    return CommandExecutor(tts_callback=tts_callback, shutdown_callback=shutdown_callback)