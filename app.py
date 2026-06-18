"""
AutoClipper AI - interfaz Streamlit
Ejecutar:  streamlit run app.py

Recibe un video local, una carpeta de videos o un link autorizado y genera:
  - Clips verticales 9:16 de hasta 90s con subtitulos quemados.
  - Un resumen de ~7 min con lo mejor del video.
  - Subtitulos automaticos (.srt) y transcripcion (.txt / .json).
"""

from __future__ import annotations

import os
import sys
import traceback

import streamlit as st
import yaml

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from src import media_utils, downloader
from src.project_manager import ProjectManager
from src.pipeline import PipelineConfig, run_pipeline


# --------------------------------------------------------------------------
# Configuracion
# --------------------------------------------------------------------------
def load_settings() -> dict:
    path = os.path.join(BASE_DIR, "config", "settings.yaml")
    try:
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except FileNotFoundError:
        return {}


SETTINGS = load_settings()

st.set_page_config(page_title="AutoClipper AI", page_icon="🎬", layout="wide")
st.title("🎬 AutoClipper AI")
st.caption(
    "Genera clips verticales 9:16, resumen de ~7 min y subtitulos "
    "automaticos — 100% local."
)

# Aviso de seguridad / uso responsable
st.warning(
    "⚠️ Uso responsable: procesa SOLO videos propios o con permiso explicito. "
    "Esta herramienta no evade DRM ni descarga contenido privado o protegido."
)


# --------------------------------------------------------------------------
# Sidebar: opciones
# --------------------------------------------------------------------------
def cfg_get(*keys, default=None):
    cur = SETTINGS
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


with st.sidebar:
    st.header("⚙️ Opciones")

    lang_label = st.selectbox(
        "Idioma", ["Automático", "Español", "Inglés"], index=0
    )
    language = {"Automático": "auto", "Español": "es", "Inglés": "en"}[lang_label]

    model_size = st.selectbox(
        "Modelo Whisper",
        ["tiny", "base", "small", "medium", "large-v3"],
        index=["tiny", "base", "small", "medium", "large-v3"].index(
            cfg_get("transcription", "model_size", default="small")
        ),
        help="Modelos mayores = mas precision pero mas lentos.",
    )

    st.divider()
    chunk_min = st.number_input(
        "Duración de chunk (min)", 1.0, 15.0,
        value=cfg_get("chunk", "duration_sec", default=300) / 60.0, step=1.0,
    )
    overlap = st.number_input(
        "Solapamiento (seg)", 0.0, 60.0,
        value=float(cfg_get("chunk", "overlap_sec", default=15)), step=1.0,
    )

    st.divider()
    clip_max = st.number_input(
        "Duración máx. de clip (seg)", 15.0, 180.0,
        value=float(cfg_get("clips", "max_duration_sec", default=90)), step=5.0,
    )
    clip_min = st.number_input(
        "Duración mín. de clip (seg)", 5.0, 120.0,
        value=float(cfg_get("clips", "min_duration_sec", default=30)), step=5.0,
    )
    max_clips = st.number_input(
        "Máx. clips", 1, 100,
        value=int(cfg_get("clips", "max_clips", default=20)), step=1,
    )

    st.divider()
    summary_min = st.number_input(
        "Duración objetivo del resumen (min)", 1.0, 30.0,
        value=cfg_get("summary", "target_duration_sec", default=420) / 60.0,
        step=1.0,
    )

    st.divider()
    make_clips = st.checkbox("Generar clips", value=True)
    make_summary = st.checkbox("Generar resumen", value=True)
    burn_subs = st.checkbox(
        "Subtítulos quemados en clips",
        value=bool(cfg_get("export", "burn_subtitles", default=True)),
    )
    summary_vertical = st.checkbox(
        "Resumen también en vertical 9:16",
        value=bool(cfg_get("export", "summary_vertical", default=False)),
    )

    st.divider()
    scene_detect_on = st.checkbox(
        "Detección de escenas (PySceneDetect)",
        value=bool(cfg_get("scene_detect", "enabled", default=False)),
        help="Ajusta los cortes de los clips a los cambios visuales.",
    )
    scene_threshold = st.number_input(
        "Sensibilidad de escena (threshold)", 5.0, 60.0,
        value=float(cfg_get("scene_detect", "threshold", default=27.0)),
        step=1.0, disabled=not scene_detect_on,
        help="Menor = más sensible (detecta más cortes).",
    )


# --------------------------------------------------------------------------
# Entrada principal
# --------------------------------------------------------------------------
st.subheader("1) Fuente del video")
tab_url, tab_file, tab_folder = st.tabs(
    ["🔗 Link autorizado", "📄 Archivo local", "📁 Carpeta"]
)

with tab_url:
    url = st.text_input("Pega un link autorizado (yt-dlp)", key="url")

with tab_file:
    file_path = st.text_input(
        "Ruta del archivo de video (.mp4 .mov .mkv .webm)", key="file_path"
    )
    uploaded = st.file_uploader(
        "...o sube un archivo", type=["mp4", "mov", "mkv", "webm"],
        key="uploaded",
    )

with tab_folder:
    folder_path = st.text_input("Ruta de la carpeta con videos", key="folder")


def check_ffmpeg_ui() -> bool:
    try:
        media_utils.check_ffmpeg()
        return True
    except media_utils.MediaError as e:
        st.error(str(e))
        return False


process = st.button("🚀 Procesar", type="primary", use_container_width=True)


# --------------------------------------------------------------------------
# Procesamiento
# --------------------------------------------------------------------------
def build_config() -> PipelineConfig:
    return PipelineConfig(
        chunk_duration=chunk_min * 60.0,
        overlap=overlap,
        language=language,
        model_size=model_size,
        device=cfg_get("transcription", "device", default="auto"),
        compute_type=cfg_get("transcription", "compute_type", default="auto"),
        beam_size=int(cfg_get("transcription", "beam_size", default=5)),
        vad_filter=bool(cfg_get("transcription", "vad_filter", default=True)),
        clip_max=clip_max,
        clip_min=clip_min,
        max_clips=int(max_clips),
        merge_gap=float(cfg_get("clips", "merge_gap_sec", default=2.5)),
        min_score=float(cfg_get("clips", "min_score", default=1.0)),
        summary_target=summary_min * 60.0,
        summary_tolerance=float(cfg_get("summary", "tolerance_sec", default=30)),
        width=int(cfg_get("export", "vertical_width", default=1080)),
        height=int(cfg_get("export", "vertical_height", default=1920)),
        fps=int(cfg_get("export", "fps", default=30)),
        crf=int(cfg_get("export", "crf", default=20)),
        preset=cfg_get("export", "preset", default="veryfast"),
        burn_subtitles=burn_subs,
        summary_vertical=summary_vertical,
        make_clips=make_clips,
        make_summary=make_summary,
        scene_detect=scene_detect_on,
        scene_threshold=scene_threshold,
        scene_snap_tolerance=float(
            cfg_get("scene_detect", "snap_tolerance_sec", default=1.0)
        ),
    )


def resolve_sources(pm: ProjectManager) -> list[str]:
    """Devuelve rutas de video segun la pestana usada."""
    allowed = tuple(cfg_get("ingest", "allowed_extensions",
                            default=[".mp4", ".mov", ".mkv", ".webm"]))
    # prioridad: archivo subido > ruta archivo > url > carpeta
    if uploaded is not None:
        tmp = os.path.join(pm.base_dir, "outputs", "_uploads")
        os.makedirs(tmp, exist_ok=True)
        dst = os.path.join(tmp, uploaded.name)
        with open(dst, "wb") as f:
            f.write(uploaded.getbuffer())
        return [dst]
    if file_path.strip():
        return downloader.ingest(file_path, os.path.join(pm.base_dir, "outputs",
                                 "_dl"), kind="file", allowed=allowed)
    if url.strip():
        st.info("Descargando con yt-dlp...")
        return downloader.ingest(url, os.path.join(pm.base_dir, "outputs",
                                 "_dl"), kind="url", allowed=allowed)
    if folder_path.strip():
        return downloader.ingest(folder_path, "", kind="folder", allowed=allowed)
    return []


if process:
    if not check_ffmpeg_ui():
        st.stop()

    pm = ProjectManager(BASE_DIR)
    try:
        sources = resolve_sources(pm)
    except Exception as e:  # noqa: BLE001
        st.error(f"Error en la ingesta: {e}")
        st.stop()

    if not sources:
        st.error("Indica un link, un archivo o una carpeta.")
        st.stop()

    cfg = build_config()
    st.subheader("2) Progreso")
    all_results = []

    for vi, video in enumerate(sources):
        st.markdown(f"**Video {vi + 1}/{len(sources)}:** `{os.path.basename(video)}`")
        bar = st.progress(0.0)
        status = st.empty()

        def cb(frac, msg, _bar=bar, _status=status):
            _bar.progress(frac)
            _status.write(msg)

        try:
            proj = pm.create_project(video)
            # copiar/registrar fuente dentro del proyecto
            import shutil
            src_in = os.path.join(proj.source_dir, os.path.basename(video))
            if os.path.abspath(video) != os.path.abspath(src_in):
                shutil.copy2(video, src_in)
            proj.source_video = src_in
            proj.save()

            res = run_pipeline(proj, cfg, progress=cb)
            all_results.append(res)
            status.success("✅ Completado")
        except Exception as e:  # noqa: BLE001
            status.error(f"❌ Error: {e}")
            with st.expander("Detalle técnico"):
                st.code(traceback.format_exc())

    st.session_state["results"] = all_results


# --------------------------------------------------------------------------
# Panel de resultados
# --------------------------------------------------------------------------
results = st.session_state.get("results", [])
if results:
    st.subheader("3) Resultados")
    for res in results:
        proj = res.project
        st.markdown(f"### 📦 {proj.name}")
        c1, c2, c3 = st.columns(3)
        c1.metric("Segmentos", len(res.segments))
        c2.metric("Clips", len(res.exported_clips))
        c3.metric(
            "Resumen (s)",
            res.summary.get("duration_sec", 0) if res.summary else 0,
        )

        st.code(proj.open_output_folder_command(), language="powershell")
        st.caption("Copia ese comando en PowerShell para abrir la carpeta de salida.")

        # tabla de clips
        if res.exported_clips:
            st.markdown("#### 🎞️ Clips")
            table = [{
                "clip": c.filename,
                "inicio": round(c.start, 1),
                "fin": round(c.end, 1),
                "duración": round(c.duration, 1),
                "score": c.score,
                "texto": (c.text[:90] + "…") if len(c.text) > 90 else c.text,
            } for c in res.exported_clips]
            st.dataframe(table, use_container_width=True, hide_index=True)

            for c in res.exported_clips:
                with st.expander(f"▶️ {c.filename}  (score {c.score})"):
                    if os.path.isfile(c.path):
                        st.video(c.path)
                    st.write(c.text)

        # resumen
        if res.summary and os.path.isfile(res.summary.get("mp4", "")):
            st.markdown("#### 🧵 Resumen ~7 min")
            st.video(res.summary["mp4"])
            cols = st.columns(3)
            for label, key in [("MP4", "mp4"), ("SRT", "srt"), ("JSON", "json")]:
                p = res.summary.get(key)
                if p and os.path.isfile(p):
                    with open(p, "rb") as f:
                        cols_idx = ["mp4", "srt", "json"].index(key)
                        cols[cols_idx].download_button(
                            f"Descargar {label}", f.read(),
                            file_name=os.path.basename(p),
                            key=f"dl_{proj.slug}_{key}",
                        )
else:
    st.info("Configura las opciones, elige una fuente y pulsa **Procesar**.")
