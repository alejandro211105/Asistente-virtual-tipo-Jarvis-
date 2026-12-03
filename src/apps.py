"""
Application and game launcher module.
"""
import subprocess
import os
import logging
import psutil
import win32gui
import win32con
from typing import Dict, List, Optional, Tuple
from pathlib import Path

from .config import load_config, get_config


class AppLauncher:
    """Handles launching and managing applications/games."""
    
    def __init__(self):
        self.config = load_config()
        self.apps = self.config.get('apps', {})
        self.logger = logging.getLogger(__name__)
        self._cache_running_apps()
    
    def _cache_running_apps(self):
        """Cache currently running applications."""
        self.running_apps = {}
        for proc in psutil.process_iter(['pid', 'name', 'exe']):
            try:
                name = proc.info['name'].lower()
                exe = proc.info['exe']
                if exe:
                    self.running_apps[name] = proc.info
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    
    def launch(self, app_name: str, args: str = "") -> bool:
        """
        Launch an application by name.
        
        Args:
            app_name: Name of the app (key from config.yaml)
            args: Optional command line arguments
            
        Returns:
            True if launched successfully
        """
        app_name_lower = app_name.lower()
        
        # Check configured apps first
        if app_name_lower in self.apps:
            return self._launch_configured_app(app_name_lower, args)
        
        # Try to find in PATH or common locations
        return self._launch_by_name(app_name, args)
    
    def _launch_configured_app(self, app_key: str, args: str = "") -> bool:
        """Launch a pre-configured application."""
        app_path = self.apps[app_key]
        
        try:
            # Handle special cases (like Discord with update.exe)
            if ' ' in app_path and not app_path.startswith('"'):
                # Split command and args
                parts = app_path.split(' ', 1)
                cmd = parts[0]
                existing_args = parts[1] if len(parts) > 1 else ""
                full_args = f"{existing_args} {args}".strip()
            else:
                cmd = app_path
                full_args = args
            
            # Expand any remaining environment variables
            cmd = os.path.expandvars(cmd)
            
            self.logger.info("Launching %s: %s %s", app_key, cmd, full_args)
            
            if full_args:
                subprocess.Popen([cmd] + full_args.split(), 
                               creationflags=subprocess.CREATE_NEW_CONSOLE)
            else:
                subprocess.Popen([cmd], creationflags=subprocess.CREATE_NEW_CONSOLE)
            
            return True
            
        except FileNotFoundError:
            self.logger.error("App not found at path: %s", cmd)
            return False
        except Exception as e:
            self.logger.error("Error launching %s: %s", app_key, e)
            return False
    
    def _launch_by_name(self, name: str, args: str = "") -> bool:
        """Try to launch by executable name."""
        # Common executable names mapping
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
            self.logger.info("Launched by name: %s", exe_name)
            return True
        except FileNotFoundError:
            self.logger.warning("Executable not found in PATH: %s", exe_name)
            return self._search_and_launch(exe_name, args)
        except Exception as e:
            self.logger.error("Error launching %s: %s", exe_name, e)
            return False
    
    def _search_and_launch(self, exe_name: str, args: str = "") -> bool:
        """Search common directories for the executable."""
        search_paths = [
            Path(os.environ.get('PROGRAMFILES', 'C:\\Program Files')),
            Path(os.environ.get('PROGRAMFILES(X86)', 'C:\\Program Files (x86)')) / 'Program Files (x86)',
            Path(os.environ.get('LOCALAPPDATA', '')),
            Path(os.environ.get('APPDATA', '')),
        ]
        
        for base_path in search_paths:
            if not base_path.exists():
                continue
            for exe_path in base_path.rglob(exe_name):
                try:
                    if args:
                        subprocess.Popen([str(exe_path)] + args.split())
                    else:
                        subprocess.Popen([str(exe_path)])
                    self.logger.info("Found and launched: %s", exe_path)
                    return True
                except Exception:
                    continue
        
        return False
    
    def close(self, app_name: str) -> bool:
        """Close an application by name."""
        app_name_lower = app_name.lower()
        closed = False
        
        for proc in psutil.process_iter(['pid', 'name']):
            try:
                if app_name_lower in proc.info['name'].lower():
                    proc.terminate()
                    closed = True
                    self.logger.info("Closed process: %s (PID: %d)", 
                                   proc.info['name'], proc.info['pid'])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        
        return closed
    
    def is_running(self, app_name: str) -> bool:
        """Check if an application is currently running."""
        app_name_lower = app_name.lower()
        for proc in psutil.process_iter(['name']):
            try:
                if app_name_lower in proc.info['name'].lower():
                    return True
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        return False
    
    def list_running(self) -> List[str]:
        """List all running applications."""
        apps = []
        for proc in psutil.process_iter(['name']):
            try:
                apps.append(proc.info['name'])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        return sorted(set(apps))
    
    def bring_to_front(self, app_name: str) -> bool:
        """Bring application window to front."""
        app_name_lower = app_name.lower()
        
        def callback(hwnd, results):
            if win32gui.IsWindowVisible(hwnd):
                _, pid = win32gui.GetWindowThreadProcessId(hwnd)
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
            win32gui.ShowWindow(results[0], win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(results[0])
            return True
        
        return False


def create_launcher() -> AppLauncher:
    """Factory function to create AppLauncher."""
    return AppLauncher()