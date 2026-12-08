# Jarvis - Asistente de Voz

Un asistente de voz personal para Windows que responde a la palabra de activación "Jarvis" y ejecuta comandos como abrir aplicaciones, juegos y buscar en internet.

## Características

- 🎤 **Detección de palabra de activación**: Responde a "Jarvis"
- 🖥️ **Abrir aplicaciones**: Lanzar cualquier programa, juego o aplicación instalada
- 🌐 **Búsqueda en internet**: Buscar en Google, YouTube, etc.
- 🎮 **Lanzador de juegos**: Juegos de Steam, Epic, Battle.net, etc.
- ⚙️ **Configurable**: Fácil de extender con nuevos comandos

## Instalación

### Opción 1: Instalador Windows (Recomendado)
1. Ejecuta `run.bat` o `run.ps1` para crear el entorno virtual e instalar dependencias
2. El instalador se creará automáticamente en la carpeta `dist/`
3. Ejecuta el instalador `.exe` para instalar Jarvis como programa de Windows

### Opción 2: Uso directo
```bash
python jarvis.py
```

## Uso

Al decir "Jarvis" seguido de un comando:
- "Jarvis abre Brave y entra en YouTube"
- "Jarvis abre Steam"
- "Jarvis busca en Google cómo hacer tortilla"
- "Jarvis abre el bloc de notas"

El programa quedará escuchando en segundo plano y mostrará una pequeña ventana flotante con visualizador de audio.

## Estructura del Proyecto

```
Jarvis/
├── jarvis.py           # Punto de entrada principal
├── index.html          # Interfaz web activa (SSE + visualizador)
├── OPENCODE_CONTEXT.txt # Contexto de arquitectura para sesiones
├── config.yaml         # Archivo de configuración
├── requirements.txt    # Dependencias Python
├── setup.py            # Configuración del instalador
├── run.bat / run.ps1   # Scripts de inicio rápido
├── test_jarvis.py      # Tests de componentes
├── README.md           # Esta documentación
└── .gitignore          # Archivos para ignorar en Git

└── src/
    ├── __init__.py
    ├── config.py       # Cargador de configuración YAML
    ├── audio.py        # Captura de audio y detección de palabra de activación
    ├── commands.py     # Parser y ejecutor de comandos
    ├── apps.py         # Lanzador de aplicaciones/juegos
    ├── web.py          # Funcionalidad de búsqueda en web
    ├── ui_web.py       # Servidor HTTP/SSE y ventana Edge
    └── tts.py          # Text-to-speech (voz masculina)
```

## Pruebas

```powershell
python -m compileall -q jarvis.py src test_jarvis.py
python -c "import jarvis"
python test_jarvis.py
```

## Configuración

Edita `config.yaml` para personalizar:
- Sensibilidad de la palabra de activación
- Rutas de aplicaciones instaladas
- Motores de búsqueda
- Configuración de voz

## Licencia

Licencia MIT