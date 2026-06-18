# 🎬 AutoClipper AI

MVP **100% local** que recibe un video (archivo, carpeta o link autorizado) y genera automáticamente:

1. **Clips cortos** verticales 9:16 (1080×1920) de hasta 90 s para TikTok / Reels / Shorts.
2. Un **resumen** de ~7 minutos con las mejores partes.
3. **Subtítulos automáticos** (`.srt`) y transcripción (`.txt` / `.json`).
4. **Subtítulos quemados** en los clips.

> ⚠️ **Uso responsable.** Procesa solo videos propios o con permiso explícito. La herramienta **no evade DRM** ni descarga contenido privado o protegido.

---

## 🧠 Arquitectura (importante)

El video **no se analiza entero de una vez**. Se divide **internamente** en bloques de 5 min con **15 s de solapamiento** (para no cortar frases). Esos bloques son **solo para procesamiento**:

```
Video original
   └─ chunks internos de 5 min (solape 15 s)  ← solo audio, solo para analizar
        └─ transcripción por chunk
             └─ timestamps locales → GLOBALES (del video original)
                  └─ scoring + fusión de momentos + ranking GLOBAL
                       └─ clips y resumen cortados DESDE EL VIDEO ORIGINAL
```

Los timestamps siempre se convierten a **globales**, y los clips/resumen finales se cortan **desde el video original**, nunca desde los chunks.

---

## 📁 Estructura

```
auto-clipper-ai/
├── app.py                 # Interfaz Streamlit
├── requirements.txt
├── README.md
├── .gitignore
├── config/
│   └── settings.yaml      # Valores por defecto (editables)
├── src/
│   ├── downloader.py      # Ingesta: link (yt-dlp), archivo, carpeta
│   ├── project_manager.py # Carpetas + metadatos JSON / SQLite
│   ├── media_utils.py     # FFmpeg / FFprobe (cortar, vertical, concat)
│   ├── chunker.py         # Bloques internos de 5 min + solape
│   ├── transcriber.py     # faster-whisper + timestamps globales
│   ├── clip_selector.py   # Scoring local + fusión + ranking
│   ├── summarizer.py      # Resumen de ~7 min
│   ├── video_editor.py    # Exportación clips 9:16 y resumen
│   ├── subtitle_utils.py  # Generación de .srt
│   └── pipeline.py        # Orquestación de todo el flujo
├── outputs/               # Resultados finales (por video)
├── projects/              # Datos de trabajo por proyecto
└── tests/
    └── test_core.py
```

---

## ✅ Requisitos previos

- **Python 3.11 o superior** (Windows).
- **FFmpeg + FFprobe** instalados y en el `PATH` (no se instalan con pip).

### Instalar FFmpeg en Windows (PowerShell)

Opción rápida con winget:

```powershell
winget install Gyan.FFmpeg
```

Cierra y reabre PowerShell, y verifica:

```powershell
ffmpeg -version
ffprobe -version
```

Si `winget` no está disponible, descarga FFmpeg desde https://www.gyan.dev/ffmpeg/builds/ , descomprime y agrega la carpeta `bin` al `PATH`.

---

## 🚀 Instalación paso a paso (Windows / PowerShell)

```powershell
# 1. Ir al proyecto
cd C:\ProyectosIA\auto-clipper-ai

# 2. Crear y activar entorno virtual
python -m venv .venv
.\.venv\Scripts\Activate.ps1

#    Si PowerShell bloquea el script de activación:
#    Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

# 3. Actualizar pip e instalar dependencias
python -m pip install --upgrade pip
pip install -r requirements.txt

# 4. (Opcional) verificar FFmpeg
ffmpeg -version
```

> La primera transcripción **descarga el modelo de Whisper** automáticamente (puede tardar). Modelos: `tiny`, `base`, `small`, `medium`, `large-v3`.

---

## ▶️ Uso

```powershell
# Con el entorno activado:
streamlit run app.py
```

Se abrirá en el navegador. Luego:

1. Elige la fuente: **link autorizado**, **archivo local** o **carpeta**.
2. Ajusta opciones (idioma, modelo, duración de chunk/solape, duración de clips, objetivo del resumen).
3. Pulsa **🚀 Procesar**.
4. Revisa el panel: tabla de clips (nombre, inicio, fin, duración, score, texto), reproductor y descargas del resumen.

Los resultados quedan en `outputs/<nombre_del_video>/`:

```
outputs/<slug>/
├── clips/
│   ├── clip_001_score_92.mp4
│   ├── clip_002_score_85.mp4
│   └── ...
├── summary/
│   ├── resumen_7min.mp4
│   ├── resumen_7min.srt
│   └── resumen_7min.json
├── transcript.txt
├── subtitles.srt
└── project.json
```

Para abrir la carpeta de salida desde PowerShell (la app te muestra el comando exacto):

```powershell
explorer "C:\ProyectosIA\auto-clipper-ai\outputs\<slug>"
```

---

## ⚙️ Configuración

Edita `config/settings.yaml` para cambiar valores por defecto (duración de chunk, solapamiento, modelo, calidad de exportación, etc.). Todo se puede sobreescribir desde la interfaz.

El **scoring** (en `src/clip_selector.py`) puntúa **alto**: frases impactantes, preguntas, consejos, advertencias, comparaciones antes/después y palabras como *error, secreto, problema, solución, dinero, truco, estrategia, importante…*; y puntúa **bajo**: silencios, frases incompletas, saludos/CTA, relleno y repeticiones.

---

## 🧪 Tests

Lógica pura (no requiere FFmpeg ni modelos):

```powershell
python tests\test_core.py
# o, si tienes pytest:
pip install pytest
python -m pytest tests\ -v
```

---

## 🩺 Solución de problemas

| Problema | Solución |
|---|---|
| `No se encontraron en el PATH: ffmpeg, ffprobe` | Instala FFmpeg y reabre la terminal. |
| Activación de `.venv` bloqueada | `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` |
| Transcripción muy lenta | Usa modelo `tiny`/`base`, o GPU (CUDA) si está disponible. |
| Descarga de link falla | Verifica que el link sea válido y que tengas permiso; no se descarga contenido protegido. |
| Subtítulos no aparecen en clips | Activa "Subtítulos quemados" y confirma que hubo transcripción. |

---

## 🔒 Seguridad y uso

- Solo videos propios o con permiso.
- No se evade DRM.
- No se descarga contenido privado/protegido.

---

## 🎬 Detección de escenas (PySceneDetect)

Opcional e integrada. Actívala en la barra lateral ("Detección de escenas"). Cuando está activa:

1. Detecta los cambios visuales del video original (`ContentDetector`).
2. **Ajusta los límites** de cada clip y de las partes del resumen al cambio de escena más cercano (dentro de la tolerancia de `config/settings.yaml` → `scene_detect.snap_tolerance_sec`), sin romper frases ni exceder la duración máxima.

Si `scenedetect`/`opencv` no están instalados, el flujo continúa normalmente y lo omite. El `threshold` controla la sensibilidad (menor = más cortes). Los cortes detectados se guardan en `projects/<slug>/work/scenes.json`.

---

## 🛣️ Roadmap (v2 ideas)

- Scoring con modelo local (LLM) para entender contexto.
- Reencuadre inteligente siguiendo al hablante.
- Estilos de subtítulos configurables.
