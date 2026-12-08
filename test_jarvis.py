#!/usr/bin/env python3
"""
Test script for Jarvis components.
"""
import json
import sys
import tempfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from src.config import load_config
from src.apps import create_launcher
from src.web import create_web_search
from src.commands import create_parser, create_executor, ParsedCommand
from src.tts import create_tts
from src.ui_web import WebInterface


def test_config():
    """Test configuration loading."""
    print("Testing config...")
    config = load_config()
    assert 'audio' in config
    assert 'apps' in config
    assert 'web' in config
    assert 'commands' in config
    print("[OK] Config loaded successfully")
    print(f"  Wake word: {config['audio']['wake_word']}")
    print(f"  Apps configured: {len(config['apps'])}")

    # Check required apps
    required_apps = ['brave', 'steam', 'rust', 'minecraft', 'vscode', 'opencode']
    for app in required_apps:
        if app in config['apps']:
            print(f"  [OK] {app}: {config['apps'][app]}")
        else:
            print(f"  [MISSING] {app}: MISSING")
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

    print("[OK] App launcher working")
    return True


def test_web():
    """Test web search."""
    print("\nTesting web search...")
    web = create_web_search()

    # Test URL building
    print("[OK] Web search initialized")
    print(f"  Default engine: {web.default_engine}")
    print(f"  Engines: {list(web.search_engines.keys())}")
    return True


def test_app_command_split():
    """Test app command splitting preserves spaced paths."""
    print("\nTesting app command splitting...")
    launcher = create_launcher()
    with tempfile.TemporaryDirectory() as d:
        exe = Path(d) / "Mi App.exe"
        exe.write_text("")
        assert launcher._split_command(str(exe)) == (str(exe), "")
        assert launcher._split_command(f'"{exe}"') == (str(exe), "")
        cmd, args = launcher._split_command(f"{exe} --flag valor")
        assert cmd == str(exe) and args == "--flag valor"
    print("[OK] Command splitting working")
    return True


def test_parser_short_verb():
    """Test public short-verb API."""
    print("\nTesting parser short-verb API...")
    parser = create_parser()
    assert parser.is_short_verb("abre") is True
    assert parser.is_short_verb("abre brave") is False
    print("[OK] Short-verb API working")
    return True


def test_executor_no_timeout_para_sistema():
    """Test system/self actions bypass the internal 3.5s executor timeout."""
    print("\nTesting executor system/self path...")
    llamadas = []
    executor = create_executor(shutdown_callback=lambda: llamadas.append("self"))
    ok, _ = executor.execute(ParsedCommand(action="self", target="close"))
    assert ok and llamadas == ["self"]

    executor2 = create_executor(tts_callback=lambda text: llamadas.append(text))
    ok, message = executor2.execute(ParsedCommand(action="system", target="apaga"))
    assert ok and "¿Seguro" in message and llamadas
    print("[OK] System/self executor path working")
    return True


def test_ui_web_smoke():
    """Test the real web interface server without opening Edge."""
    print("\nTesting web interface smoke...")
    ui = WebInterface(
        config={"ui": {"width": 550, "height": 380}, "apps": {"edge": sys.executable}},
        project_dir=Path(__file__).parent,
    )
    ui._launch_browser = lambda: None
    ui.start()
    try:
        with urllib.request.urlopen(ui.url, timeout=3) as response:
            assert response.status == 200 and b"visualizer" in response.read()
        with urllib.request.urlopen(ui.url + "state", timeout=3) as response:
            assert json.loads(response.read())["state"] == 0
        with urllib.request.urlopen(ui.url + "events", timeout=3) as response:
            assert response.headers.get_content_type() == "text/event-stream"
            assert response.readline().startswith(b"data: ")
    finally:
        ui.close()
    print("[OK] Web interface smoke working")
    return True


def test_commands():
    """Test command parsing."""
    print("\nTesting command parser...")
    parser = create_parser()

    test_commands = [
        ("abre brave y entra en youtube", 'open', 'brave', 'youtube'),
        ("abre bloc de notas", 'open', 'notepad', ''),
        ("abre breiv", 'open', 'brave', ''),
        ("abre el nabegador", 'open', 'brave', ''),
        ("abre crom", 'open', 'chrome', ''),
        ("abre opencode", 'open', 'opencode', ''),
        ("busca en google python tutorial", 'search', 'python tutorial', 'google'),
        ("busca en youtube música relajante", 'search', 'musica relajante', 'youtube'),
        ("youtube gatos graciosos", 'youtube', 'gatos graciosos', ''),
        ("cierra notepad", 'close', 'notepad', ''),
        ("cierra breiv", 'close', 'brave', ''),
        ("cierra yarvis", 'self', 'close', ''),
        ("apaga", 'system', 'apaga', ''),
        ("reinicia", 'system', 'reinicia', ''),
        ("cierra jarvis", 'self', 'close', ''),
        ("apaga jarvis", 'self', 'close', ''),
    ]

    all_passed = True
    for cmd_text, expected_action, expected_target, expected_args in test_commands:
        parsed = parser.parse(cmd_text)
        if parsed:
            ok = (parsed.action == expected_action and
                  expected_target in parsed.target and
                  (not expected_args or expected_args in parsed.args))
            status = "[OK]" if ok else "[FAIL]"
            print(f"  {status} '{cmd_text}' -> {parsed.action}: {parsed.target} (args: '{parsed.args}')")
            if not ok:
                all_passed = False
        else:
            print(f"  [FAIL] '{cmd_text}' -> NOT RECOGNIZED")
            all_passed = False

    if all_passed:
        print("[OK] Command parser working")
    return all_passed


def test_tts():
    """Test TTS."""
    print("\nTesting TTS...")
    tts = create_tts()

    if tts.engine:
        print("[OK] TTS engine initialized")
        voices = tts.list_voices()
        print(f"  Available voices: {len(voices)}")

        # Test male voice detection
        male_idx, male_id = tts.find_male_voice()
        if male_idx is not None:
            print(f"  Male voice found: index={male_idx}, id={male_id}")
        else:
            print("  [WARN] No male voice detected (will use default)")
    else:
        print("[WARN] TTS engine not available")

    return True


def test_no_sensitive_data():
    """Verify no sensitive data in config or code."""
    print("\nTesting for sensitive data...")
    import os

    # Check config.yaml for real paths with actual usernames
    config = load_config()
    issues = []

    # Check apps for non-expanded env vars that might leak info
    for app, path in config.get('apps', {}).items():
        if '%USERNAME%' not in path and 'C:\\Users\\' in path and not os.path.expandvars(path) == path:
            # Check if it contains a real username (not env var)
            if 'Alejandro' in path or 'alejandro' in path:
                issues.append(f"App {app} has hardcoded username in path: {path}")

    # Check for API keys, tokens, passwords
    sensitive_patterns = ['api_key', 'apikey', 'token', 'password', 'secret', 'key=']
    config_str = str(config).lower()
    for pattern in sensitive_patterns:
        if pattern in config_str:
            issues.append(f"Potential sensitive data pattern found: {pattern}")

    if issues:
        print("[FAIL] Sensitive data issues found:")
        for issue in issues:
            print(f"  - {issue}")
        return False
    else:
        print("[OK] No sensitive data detected")
        return True


def main():
    """Run all tests."""
    print("=" * 50)
    print("Jarvis Component Tests")
    print("=" * 50)

    tests = [
        ("Config", test_config),
        ("App Launcher", test_apps),
        ("App Command Split", test_app_command_split),
        ("Web Search", test_web),
        ("Command Parser", test_commands),
        ("Parser Short Verb", test_parser_short_verb),
        ("Executor System/Self", test_executor_no_timeout_para_sistema),
        ("Web Interface Smoke", test_ui_web_smoke),
        ("TTS", test_tts),
        ("Security Check", test_no_sensitive_data),
    ]

    passed = 0
    failed = 0

    for name, test in tests:
        try:
            result = test()
            if result:
                passed += 1
            else:
                failed += 1
                print(f"[FAIL] {name} FAILED")
        except Exception as e:
            print(f"[FAIL] {name} FAILED: {e}")
            failed += 1

    print("\n" + "=" * 50)
    print(f"Results: {passed} passed, {failed} failed")
    print("=" * 50)

    return failed == 0


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)