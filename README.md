# Jarvis - Voice Assistant

A personal voice assistant for Windows that responds to "Jarvis" wake word and executes commands like opening applications, games, and searching the web.

## Features

- 🎤 **Wake word detection**: Responds to "Jarvis"
- 🖥️ **Open applications**: Launch any installed program, game, or app
- 🌐 **Web search**: Search Google, YouTube, etc.
- 🎮 **Game launcher**: Start games from Steam, Epic, Battle.net, etc.
- ⚙️ **Configurable**: Easy to extend with new commands

## Installation

```bash
pip install -r requirements.txt
```

## Usage

```bash
python jarvis.py
```

Say "Jarvis" followed by your command:
- "Jarvis abre Brave y entra en YouTube"
- "Jarvis abre Steam"
- "Jarvis busca en Google cómo hacer tortilla"
- "Jarvis abre el bloc de notas"

## Project Structure

```
Jarvis/
├── jarvis.py           # Main entry point
├── config.yaml         # Configuration file
├── requirements.txt    # Python dependencies
├── src/
│   ├── __init__.py
│   ├── audio.py        # Audio capture and wake word detection
│   ├── commands.py     # Command parsing and execution
│   ├── apps.py         # Application/game launcher
│   └── web.py          # Web search functionality
├── .gitignore
└── LICENSE
```

## Configuration

Edit `config.yaml` to customize:
- Wake word sensitivity
- Application paths
- Search engines
- Language settings

## License

MIT License