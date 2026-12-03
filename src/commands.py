"""
Módulo de parsing y ejecución de comandos.
"""
import re
import logging
import subprocess
import threading
from typing import Optional, Tuple, List, Callable
from dataclasses import dataclass

from .config import load_config
from .apps import AppLauncher
from .web import WebSearch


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
        
        # Compile patterns for efficiency
        self.patterns = self._compile_patterns()
    
    def _compile_patterns(self) -> dict:
        """Compilar patrones regex para coincidencia de comandos."""
        patterns = {}
        
        # Patrones de abrir
        open_verbs = '|'.join(self.cmd_config.get('open', ['abre', 'abrir']))
        patterns['open'] = re.compile(
            rf'^\s*(?:{open_verbs})\s+(.+?)(?:\s+y\s+entra\s+en\s+(.+))?\s*$',
            re.IGNORECASE
        )
        
        # Patrones de buscar
        search_verbs = '|'.join(self.cmd_config.get('search', ['busca', 'buscar']))
        patterns['search'] = re.compile(
            rf'^\s*(?:{search_verbs})\s+(?:en\s+(\w+)\s+)?(.+)\s*$',
            re.IGNORECASE
        )
        
        # Patrones de YouTube
        yt_verbs = '|'.join(self.cmd_config.get('youtube', ['youtube', 'yt']))
        patterns['youtube'] = re.compile(
            rf'^\s*(?:{yt_verbs})\s+(.+)\s*$',
            re.IGNORECASE
        )
        
        # Patrones de cerrar
        close_verbs = '|'.join(self.cmd_config.get('close', ['cierra', 'cerrar']))
        patterns['close'] = re.compile(
            rf'^\s*(?:{close_verbs})\s+(.+)\s*$',
            re.IGNORECASE
        )
        
        # Patrones de sistema (apagar, reiniciar - sin suspender)
        sys_verbs = '|'.join(self.cmd_config.get('system', ['apaga', 'reinicia']))
        patterns['system'] = re.compile(
            rf'^\s*(?:{sys_verbs})(?:\s+(?:el|la)\s+(?:equipo|pc|computadora|computador|máquina))?\s*$',
            re.IGNORECASE
        )
        
        # Patrones de self (cerrar Jarvis)
        self_verbs = '|'.join(self.cmd_config.get('self', ['cierra jarvis', 'apaga jarvis', 'termina jarvis', 'desactiva jarvis']))
        patterns['self'] = re.compile(
            rf'^\s*(?:{self_verbs})\s*$',
            re.IGNORECASE
        )
        
        return patterns
    
    def parse(self, text: str) -> Optional[ParsedCommand]:
        """Parsear texto natural en un comando estructurado.
        
        Args:
            text: Texto crudo (después de la palabra de activación)
            
        Returns:
            ParsedCommand o None si no reconocido
        """
        text = text.strip().lower()
        self.logger.debug("Parseando comando: %s", text)
        
        # Try self (close jarvis)
        match = self.patterns['self'].match(text)
        if match:
            return ParsedCommand(
                action='self',
                target='close',
                raw=text
            )
        
        # Try open with "y entra en" (e.g., "abre brave y entra en youtube")
        match = self.patterns['open'].match(text)
        if match:
            app = match.group(1).strip()
            destination = match.group(2).strip() if match.group(2) else ""
            return ParsedCommand(
                action='open',
                target=app,
                args=destination,
                raw=text
            )
        
        # Try search with engine specification
        match = self.patterns['search'].match(text)
        if match:
            engine = match.group(1).strip() if match.group(1) else None
            query = match.group(2).strip()
            return ParsedCommand(
                action='search',
                target=query,
                args=engine or "",
                raw=text
            )
        
        # Try YouTube
        match = self.patterns['youtube'].match(text)
        if match:
            query = match.group(1).strip()
            return ParsedCommand(
                action='youtube',
                target=query,
                raw=text
            )
        
        # Try close
        match = self.patterns['close'].match(text)
        if match:
            target = match.group(1).strip()
            return ParsedCommand(
                action='close',
                target=target,
                raw=text
            )
        
        # Try system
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
    
    def __init__(self, tts_callback: Callable[[str], None] = None, shutdown_callback: Callable[[], None] = None):
        self.launcher = AppLauncher()
        self.web = WebSearch()
        self.logger = logging.getLogger(__name__)
        self.tts_callback = tts_callback
        self.shutdown_callback = shutdown_callback
        self._pending_confirmation = None  # Para comando de sistema
    
    def execute(self, cmd: ParsedCommand) -> Tuple[bool, str]:
        """Ejecutar un comando parsed.
        
        Returns:
            Tupla de (éxito, mensaje)
        """
        self.logger.info("Ejecutando: %s -> %s", cmd.action, cmd.target)
        
        try:
            if cmd.action == 'open':
                return self._execute_open(cmd)
            elif cmd.action == 'search':
                return self._execute_search(cmd)
            elif cmd.action == 'youtube':
                return self._execute_youtube(cmd)
            elif cmd.action == 'close':
                return self._execute_close(cmd)
            elif cmd.action == 'system':
                return self._execute_system(cmd)
            elif cmd.action == 'self':
                return self._execute_self(cmd)
            else:
                return False, f"Acción desconocida: {cmd.action}"
                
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
            # Primero abrir la app
            success = self.launcher.launch(app)
            if not success:
                return False, f"No pude abrir {app}"
            
            # Luego navegar a destino (para navegadores)
            if destination and self._is_browser(app):
                # Esperar un poco a que el navegador arranque
                import time
                time.sleep(2)
                return self.web.search(destination), f"Abierto {app} y buscando {destination}"
            
            return True, f"Abierto {app}"
        
        # Abrir simple
        success = self.launcher.launch(app)
        if success:
            return True, f"Abriendo {app}"
        return False, f"No pude abrir {app}. ¿Está instalado?"
    
    def _execute_search(self, cmd: ParsedCommand) -> Tuple[bool, str]:
        """Ejecutar comando de búsqueda."""
        query = cmd.target
        engine = cmd.args if cmd.args else None
        
        success = self.web.search(query, engine)
        if success:
            engine_name = engine or "Google"
            return True, f"Buscando '{query}' en {engine_name}"
        return False, "Error al realizar la búsqueda"
    
    def _execute_youtube(self, cmd: ParsedCommand) -> Tuple[bool, str]:
        """Ejecutar búsqueda en YouTube."""
        query = cmd.target
        success = self.web.search_youtube(query)
        if success:
            return True, f"Buscando '{query}' en YouTube"
        return False, "Error al buscar en YouTube"
    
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