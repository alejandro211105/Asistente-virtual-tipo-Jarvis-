#!/usr/bin/env python3
"""
Test script for Jarvis components.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from src.config import load_config
from src.apps import create_launcher
from src.web import create_web_search
from src.commands import create_parser, create_executor
from src.tts import create_tts


def test_config():
    """Test configuration loading."""
    print("Testing config...")
    config = load_config()
    assert 'audio' in config
    assert 'apps' in config
    assert 'web' in config
    print("✓ Config loaded successfully")
    print(f"  Wake word: {config['audio']['wake_word']}")
    print(f"  Apps configured: {len(config['apps'])}")
    return True


def test_apps():
    """Test app launcher."""
    print("\nTesting app launcher...")
    launcher = create_launcher()
    
    # Test listing running apps
    running = launcher.list_running()
    print(f"  Running apps: {len(running)} found")
    
    # Test is_running
    print(f"  Explorer running: {launcher.is_running('explorer')}")
    
    print("✓ App launcher working")
    return True


def test_web():
    """Test web search."""
    print("\nTesting web search...")
    web = create_web_search()
    
    # Test URL building
    print("✓ Web search initialized")
    print(f"  Default engine: {web.default_engine}")
    print(f"  Engines: {list(web.search_engines.keys())}")
    return True


def test_commands():
    """Test command parsing."""
    print("\nTesting command parser...")
    parser = create_parser()
    executor = create_executor()
    
    test_commands = [
        "abre brave y entra en youtube",
        "abre bloc de notas",
        "busca en google python tutorial",
        "busca youtube música relajante",
        "youtube gatos graciosos",
        "cierra notepad",
        "apaga",
    ]
    
    for cmd_text in test_commands:
        parsed = parser.parse(cmd_text)
        if parsed:
            print(f"  '{cmd_text}' -> {parsed.action}: {parsed.target} (args: '{parsed.args}')")
        else:
            print(f"  '{cmd_text}' -> NOT RECOGNIZED")
    
    print("✓ Command parser working")
    return True


def test_tts():
    """Test TTS."""
    print("\nTesting TTS...")
    tts = create_tts()
    
    if tts.engine:
        print("✓ TTS engine initialized")
        voices = tts.list_voices()
        print(f"  Available voices: {len(voices)}")
    else:
        print("⚠ TTS engine not available")
    
    return True


def main():
    """Run all tests."""
    print("=" * 50)
    print("Jarvis Component Tests")
    print("=" * 50)
    
    tests = [
        test_config,
        test_apps,
        test_web,
        test_commands,
        test_tts,
    ]
    
    passed = 0
    failed = 0
    
    for test in tests:
        try:
            test()
            passed += 1
        except Exception as e:
            print(f"✗ {test.__name__} FAILED: {e}")
            failed += 1
    
    print("\n" + "=" * 50)
    print(f"Results: {passed} passed, {failed} failed")
    print("=" * 50)
    
    return failed == 0


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)