"""
Web search functionality module.
"""
import webbrowser
import urllib.parse
import logging
from typing import Optional, Dict

from .config import load_config


class WebSearch:
    """Handles web searches and opening URLs."""
    
    def __init__(self):
        self.config = load_config()
        self.web_config = self.config.get('web', {})
        self.search_engines = self.web_config.get('search_engines', {})
        self.default_engine = self.web_config.get('default_search_engine', 'google')
        self.logger = logging.getLogger(__name__)
    
    def search(self, query: str, engine: str = None) -> bool:
        """
        Perform a web search.
        
        Args:
            query: Search query
            engine: Search engine to use (google, youtube, duckduckgo, etc.)
            
        Returns:
            True if browser opened successfully
        """
        if engine is None:
            engine = self.default_engine
        
        engine = engine.lower()
        
        if engine not in self.search_engines:
            self.logger.warning("Unknown search engine: %s, using default", engine)
            engine = self.default_engine
        
        url_template = self.search_engines[engine]
        encoded_query = urllib.parse.quote(query)
        url = url_template.format(query=encoded_query)
        
        self.logger.info("Searching %s for: %s", engine, query)
        return self.open_url(url)
    
    def open_url(self, url: str) -> bool:
        """Open a URL in the default browser."""
        try:
            webbrowser.open(url)
            self.logger.info("Opened URL: %s", url)
            return True
        except Exception as e:
            self.logger.error("Error opening URL: %s", e)
            return False
    
    def search_youtube(self, query: str) -> bool:
        """Search YouTube specifically."""
        return self.search(query, 'youtube')
    
    def search_google(self, query: str) -> bool:
        """Search Google specifically."""
        return self.search(query, 'google')
    
    def open_website(self, url: str) -> bool:
        """Open a specific website URL."""
        if not url.startswith(('http://', 'https://')):
            url = 'https://' + url
        return self.open_url(url)


def create_web_search() -> WebSearch:
    """Factory function to create WebSearch."""
    return WebSearch()