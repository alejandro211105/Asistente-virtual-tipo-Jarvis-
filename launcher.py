#!/usr/bin/env python3
"""
Launcher para Jarvis - Maneja primera ejecución (configuración de usuario)
y luego lanza la aplicación principal.
Las dependencias ya vienen empaquetadas en el .exe.
"""
import sys
import os
from pathlib import Path

def get_app_dir():
    """Obtiene el directorio de la aplicación (funciona tanto en script como en exe)."""
    if getattr(sys, 'frozen', False):
        # Ejecutándose como exe compilado - sys._MEIPASS es el directorio temporal de extracción
        return Path(sys._MEIPASS)
    else:
        # Ejecutándose como script
        return Path(__file__).parent

def get_config_dir():
    """Obtiene el directorio de configuración (donde se guarda el marcador)."""
    if getattr(sys, 'frozen', False):
        # Ejecutándose como exe compilado - usar directorio del exe para config persistente
        return Path(sys.executable).parent
    else:
        # Ejecutándose como script
        return Path(__file__).parent

def is_first_run(config_dir):
    """Verifica si es la primera ejecucion buscando un marcador."""
    marker_file = config_dir / '.jarvis_installed'
    return not marker_file.exists()

def mark_installed(config_dir):
    """Marca la instalacion como completada."""
    marker_file = config_dir / '.jarvis_installed'
    marker_file.write_text('installed', encoding='utf-8')

def launch_jarvis(app_dir):
    """Lanza la aplicación principal Jarvis."""
    print("=== Iniciando Jarvis ===")
    
    # Cambiar al directorio de la app
    os.chdir(app_dir)
    
    # Importar y ejecutar main
    sys.path.insert(0, str(app_dir))
    sys.path.insert(0, str(app_dir / 'src'))
    
    try:
        from jarvis import main
        main()
    except ImportError as e:
        print(f"ERROR importando jarvis: {e}")
        return False
    except KeyboardInterrupt:
        print("\nJarvis detenido por el usuario")
    except Exception as e:
        print(f"ERROR ejecutando Jarvis: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    return True

def main():
    app_dir = get_app_dir()
    config_dir = get_config_dir()
    print(f"Directorio de la aplicación: {app_dir}")
    print(f"Directorio de configuración: {config_dir}")
    
    # Verificar primera ejecución (solo para mostrar mensaje de bienvenida)
    if is_first_run(config_dir):
        print("=== Bienvenido a Jarvis! (Primera ejecucion) ===")
        mark_installed(config_dir)
        print("[OK] Configuracion guardada. Iniciando...\n")
    else:
        print("=== Jarvis ===")
        print("Iniciando...\n")
    
    # Lanzar Jarvis
    launch_jarvis(app_dir)
    return 0

if __name__ == '__main__':
    sys.exit(main())