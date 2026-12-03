"""
Módulo de funcionalidad de búsqueda web.
"""
import webbrowser
import urllib.parse
import logging
from typing import Optional, Dict

from .config import load_config


class WebSearch:
    """Maneja búsquedas web y apertura de URLs."""
    
    def __init__(self):
        self.config = load_config()
        self.web_config = self.config.get('web', {})
        self.search_engines = self.web_config.get('search_engines', {})
        self.default_engine = self.web_config.get('default_search_engine', 'google')
        self.logger = logging.getLogger(__name__)
    
    def search(self, query: str, engine: str = None) -> bool:
        """
        Realizar una búsqueda web.
        
        Args:
            query: Consulta de búsqueda
            engine: Motor de búsqueda a usar (google, youtube, duckduckgo, etc.)
            
        Returns:
            True si se abrió el navegador exitosamente
        """
        if engine is None:
            engine = self.default_engine
        
        engine = engine.lower()
        
        if engine not in self.search_engines:
            self.logger.warning("Motor de búsqueda desconocido: %s, usando por defecto", engine)
            engine = self.default_engine
        
        url_template = self.search_engines[engine]
        encoded_query = urllib.parse.quote(query)
        url = url_template.format(query=encoded_query)
        
        self.logger.info("Buscando en %s: %s", engine, query)
        return self.open_url(url)
    
    def open_url(self, url: str) -> bool:
        """Abrir una URL en el navegador por defecto."""
        try:
            webbrowser.open(url)
            self.logger.info("URL abierta: %s", url)
            return True
        except Exception as e:
            self.logger.error("Error abriendo URL: %s", e)
            return False
    
    def search_youtube(self, query: str) -> bool:
        """Buscar específicamente en YouTube."""
        return self.search(query, 'youtube')
    
    def search_google(self, query: str) -> bool:
        """Buscar específicamente en Google."""
        return self.search(query, 'google')
    
    def open_website(self, url: str) -> bool:
        """Abrir una URL específica de sitio web."""
        if not url.startswith(('http://', 'https://')):
            url = 'https://' + url
        return self.open_url(url)


def create_web_search() -> WebSearch:
    """Función factory para crear WebSearch."""
    return WebSearch()