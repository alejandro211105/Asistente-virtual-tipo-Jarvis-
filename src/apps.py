"""
Módulo de lanzador de aplicaciones y juegos.
"""
import subprocess
import os
import re
import shutil
import time
import logging
import difflib
import psutil
import win32gui
import win32con
import win32process
from typing import List
from pathlib import Path

from .config import load_config


# Comando (posiblemente con argumentos) y ejecutable separados por el sufijo .exe.
_APP_CMD_RE = re.compile(
    r'^(?P<cmd>.+?\.(?:exe|bat|cmd|lnk))(?:\s+(?P<args>.*))?$',
    re.IGNORECASE,
)


class AppLauncher:
    """Maneja el lanzamiento y gestión de aplicaciones/juegos."""

    def __init__(self):
        self.config = load_config()
        self.apps = self.config.get('apps', {})
        self.logger = logging.getLogger(__name__)

    @staticmethod
    def _split_command(app_path: str) -> tuple[str, str]:
        """Separar ejecutable y argumentos sin romper rutas con espacios."""
        expanded = os.path.expandvars(app_path).strip()
        if expanded.startswith('"') and expanded.endswith('"'):
            return expanded[1:-1], ""
        match = _APP_CMD_RE.match(expanded)
        if match and Path(match.group("cmd")).is_file():
            return match.group("cmd"), (match.group("args") or "").strip()
        return expanded, ""

    def launch(self, app_name: str, args: str = "") -> bool:
        """
        Lanzar una aplicación por nombre.

        Args:
            app_name: Nombre de la app (clave de config.yaml)
            args: Argumentos opcionales de línea de comandos

        Returns:
            True si se lanzó exitosamente
        """
        app_name_lower = app_name.lower()

        # Resolver nombres parciales o mal reconocidos (p. ej. "bra"/"breiv" -> "brave")
        if app_name_lower not in self.apps:
            for key in self.apps:
                if len(app_name_lower) >= 3 and (key.startswith(app_name_lower) or app_name_lower.startswith(key)):
                    self.logger.info("App '%s' interpretada como '%s'", app_name, key)
                    app_name_lower = key
                    break
        if app_name_lower not in self.apps and len(app_name_lower) >= 3:
            similares = difflib.get_close_matches(
                app_name_lower, list(self.apps.keys()), n=1, cutoff=0.6
            )
            if similares:
                self.logger.info("App '%s' interpretada como '%s'", app_name, similares[0])
                app_name_lower = similares[0]

        # Verificar apps configuradas primero
        if app_name_lower in self.apps:
            return self._launch_configured_app(app_name_lower, args)

        # Intentar encontrar en PATH o ubicaciones comunes
        return self._launch_by_name(app_name, args)

    def _launch_configured_app(self, app_key: str, args: str = "") -> bool:
        """Lanzar una aplicación pre-configurada."""
        app_path = self.apps[app_key]
        cmd, existing_args = self._split_command(app_path)
        full_args = f"{existing_args} {args}".strip()

        self.logger.info("Lanzando %s: %s %s", app_key, cmd, full_args)
        return self._launch_path(Path(cmd), full_args, new_console=True)

    def _launch_path(self, path: Path, args: str = "", *, new_console: bool = False) -> bool:
        """Lanzar un ejecutable concreto con argumentos opcionales."""
        command = [str(path)] + (args.split() if args else [])
        try:
            kwargs = {'creationflags': subprocess.CREATE_NEW_CONSOLE} if new_console else {}
            subprocess.Popen(command, **kwargs)
            self.logger.info("Lanzado: %s", path)
            return True
        except Exception as e:
            self.logger.error("Error lanzando %s: %s", path, e)
            return False

    def _launch_by_name(self, name: str, args: str = "") -> bool:
        """Intentar lanzar por nombre de ejecutable."""
        # Mapeo común de nombres de ejecutables
        exe_map = {
            'navegador': 'chrome.exe',
            'browser': 'chrome.exe',
            'bloc de notas': 'notepad.exe',
            'notepad': 'notepad.exe',
            'calculadora': 'calc.exe',
            'calculator': 'calc.exe',
            'terminal': 'cmd.exe',
            'cmd': 'cmd.exe',
            'powershell': 'powershell.exe',
            'explorador': 'explorer.exe',
            'explorer': 'explorer.exe',
            'administrador de tareas': 'taskmgr.exe',
            'task manager': 'taskmgr.exe',
        }

        exe_name = exe_map.get(name.lower(), name)
        if not exe_name.endswith('.exe'):
            exe_name += '.exe'

        try:
            if args:
                subprocess.Popen([exe_name] + args.split())
            else:
                subprocess.Popen([exe_name])
            self.logger.info("Lanzado por nombre: %s", exe_name)
            return True
        except FileNotFoundError:
            self.logger.warning("Ejecutable no encontrado en PATH: %s", exe_name)
            return self._search_and_launch(exe_name, args)
        except Exception as e:
            self.logger.error("Error lanzando %s: %s", exe_name, e)
            return False

    def launch_via_windows_search(self, app_name: str) -> bool:
        """Lanzar aplicación usando el buscador de Windows (tecla Win + escribir)."""
        try:
            import pyautogui

            self.logger.info("Usando búsqueda de Windows para: %s", app_name)

            # Presionar tecla Win
            pyautogui.press('win')
            time.sleep(0.3)

            # Escribir el nombre de la app
            pyautogui.write(app_name, interval=0.02)
            time.sleep(0.5)

            # Presionar Enter
            pyautogui.press('enter')
            time.sleep(0.5)

            return True
        except ImportError:
            self.logger.warning("pyautogui no instalado, usando fallback")
            return self._fallback_windows_search(app_name)
        except Exception as e:
            self.logger.error("Error en búsqueda Windows: %s", e)
            return self._fallback_windows_search(app_name)

    def _fallback_windows_search(self, app_name: str) -> bool:
        """Fallback usando cmd para búsqueda de Windows."""
        try:
            # Usar start "" con el nombre para que Windows lo busque
            subprocess.Popen(f'start "" "{app_name}"', shell=True)
            self.logger.info("Fallback Windows search para: %s", app_name)
            return True
        except Exception as e:
            self.logger.error("Error en fallback Windows search: %s", e)
            return False

    def _search_and_launch(self, exe_name: str, args: str = "") -> bool:
        """Buscar el ejecutable en PATH/registro y en directorios comunes (acotado)."""
        found = shutil.which(exe_name)
        if found:
            return self._launch_path(Path(found), args)

        try:
            result = subprocess.run(
                ["where", exe_name],
                capture_output=True, text=True, timeout=2,
            )
            if result.returncode == 0:
                for line in result.stdout.splitlines():
                    candidate = Path(line.strip())
                    if candidate.is_file() and self._launch_path(candidate, args):
                        return True
        except Exception:
            pass

        roots = [
            Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs',
            Path(os.environ.get('PROGRAMFILES', r'C:\Program Files')),
            Path(os.environ.get('PROGRAMFILES(X86)', r'C:\Program Files (x86)')),
        ]
        deadline = time.monotonic() + 2
        for base_path in roots:
            if not base_path.exists():
                continue
            for pattern in (f'*/{exe_name}', f'*/*/{exe_name}', f'*/*/*/{exe_name}'):
                for exe_path in base_path.glob(pattern):
                    if time.monotonic() > deadline:
                        return False
                    if exe_path.is_file() and self._launch_path(exe_path, args):
                        return True
        return False

    def close(self, app_name: str) -> bool:
        """Cerrar una aplicación por nombre."""
        app_name_lower = app_name.lower()
        closed = False

        for proc in psutil.process_iter(['pid', 'name']):
            try:
                if app_name_lower in proc.info['name'].lower():
                    proc.terminate()
                    closed = True
                    self.logger.info("Cerrado proceso: %s (PID: %d)",
                                   proc.info['name'], proc.info['pid'])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        return closed

    def is_running(self, app_name: str) -> bool:
        """Verificar si una aplicación está actualmente en ejecución."""
        app_name_lower = app_name.lower()
        for proc in psutil.process_iter(['name']):
            try:
                if app_name_lower in proc.info['name'].lower():
                    return True
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        return False

    def list_running(self) -> List[str]:
        """Listar todas las aplicaciones en ejecución."""
        apps = []
        for proc in psutil.process_iter(['name']):
            try:
                apps.append(proc.info['name'])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        return sorted(set(apps))

    def bring_to_front(self, app_name: str) -> bool:
        """Traer ventana de aplicación al frente (incluye minimizadas)."""
        app_name_lower = app_name.lower()

        def callback(hwnd, results):
            # Incluir ventanas visibles Y minimizadas (iconic)
            if win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                try:
                    proc = psutil.Process(pid)
                    if app_name_lower in proc.name().lower():
                        results.append(hwnd)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            return True

        results = []
        win32gui.EnumWindows(callback, results)

        if results:
            # SW_RESTORE restaura tanto minimizadas como maximizadas
            win32gui.ShowWindow(results[0], win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(results[0])
            return True

        return False


def create_launcher() -> AppLauncher:
    """Función factory para crear AppLauncher."""
    return AppLauncher()