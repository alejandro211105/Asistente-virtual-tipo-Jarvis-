"""
Módulo de carga de configuración.
"""
import yaml
import os
from pathlib import Path
from typing import Dict, Any


_CONFIG_CACHE: Dict[str, Any] = {}


def load_config(config_path: str = None) -> Dict[str, Any]:
    """Cargar configuración desde archivo YAML."""
    global _CONFIG_CACHE
    
    if _CONFIG_CACHE:
        return _CONFIG_CACHE
    
    if config_path is None:
        # Por defecto a config.yaml en la raíz del proyecto
        project_root = Path(__file__).parent.parent
        config_path = project_root / "config.yaml"
    
    config_path = Path(config_path)
    
    if not config_path.exists():
        raise FileNotFoundError(f"Archivo de configuración no encontrado: {config_path}")
    
    with open(config_path, 'r', encoding='utf-8') as f:
        config = yaml.safe_load(f)
    
    # Expandir variables de entorno en las rutas
    config = _expand_env_vars(config)
    
    _CONFIG_CACHE = config
    return config


def _expand_env_vars(obj: Any) -> Any:
    """Expandir recursivamente variables de entorno en strings."""
    if isinstance(obj, str):
        return os.path.expandvars(obj)
    elif isinstance(obj, dict):
        return {k: _expand_env_vars(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [_expand_env_vars(item) for item in obj]
    return obj


def get_config(key: str, default=None) -> Any:
    """Obtener un valor específico de configuración usando notación punto."""
    config = load_config()
    keys = key.split('.')
    value = config
    for k in keys:
        if isinstance(value, dict):
            value = value.get(k)
        else:
            return default
        if value is None:
            return default
    return value


def reload_config():
    """Forzar recarga de configuración desde el archivo."""
    global _CONFIG_CACHE
    _CONFIG_CACHE = {}
    return load_config()