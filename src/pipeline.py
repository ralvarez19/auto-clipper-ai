"""
pipeline.py
Orquesta el flujo completo de un video, de inicio a fin:

ingesta -> chunking interno (5 min, solape 15s) -> transcripcion ->
timestamps globales -> scoring/seleccion -> clips 9:16 -> resumen 7 min.

Esta separado de app.py para que la logica sea reutilizable y testeable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from . import media_utils
from .project_manager import Project, write_json
from .chunker import make_chunks
from .transcriber import transcribe_chunks, save_outputs, Segment
from .clip_selector import select_clips, Clip
from .summarizer import build_summary, total_duration
from .video_editor import export_clips, export_summary, ExportedClip


ProgressCb = Optional[Callable[[float, str], None]]


@dataclass
class PipelineConfig:
    chunk_duration: float = 300.0
    overlap: float = 15.0
    language: str = "auto"
    model_size: str = "small"
    device: str = "auto"
    compute_type: str = "auto"
    beam_size: int = 5
    vad_filter: bool = True
    clip_max: float = 90.0
    clip_min: float = 30.0
    max_clips: int = 20
    merge_gap: float = 2.5
    min_score: float = 1.0
    summary_target: float = 420.0
    summary_tolerance: float = 30.0
    width: int = 1080
    height: int = 1920
    fps: int = 30
    crf: int = 20
    preset: str = "veryfast"
    burn_subtitles: bool = True
    summary_vertical: bool = False
    make_clips: bool = True
    make_summary: bool = True
    # --- deteccion de escenas (PySceneDetect, opcional) ---
    scene_detect: bool = False
    scene_threshold: float = 27.0
    scene_snap_tolerance: float = 1.0


@dataclass
class PipelineResult:
    project: Project
    info: media_utils.MediaInfo
    segments: list[Segment] = field(default_factory=list)
    clips: list[Clip] = field(default_factory=list)
    exported_clips: list[ExportedClip] = field(default_factory=list)
    summary: dict = field(default_factory=dict)
    summary_parts: list = field(default_factory=list)


def _report(cb: ProgressCb, frac: float, msg: str) -> None:
    if cb:
        cb(max(0.0, min(1.0, frac)), msg)


def run_pipeline(
    project: Project,
    cfg: PipelineConfig,
    progress: ProgressCb = None,
) -> PipelineResult:
    media_utils.check_ffmpeg()
    src = project.source_video

    _report(progress, 0.02, "Analizando video (ffprobe)")
    info = media_utils.probe(src)
    project.meta["duration"] = info.duration
    project.meta["resolution"] = f"{info.width}x{info.height}"
    project.save()

    if not info.has_audio:
        raise media_utils.MediaError(
            "El video no tiene audio; no se puede transcribir."
        )

    # --- 1. Chunking interno ---
    _report(progress, 0.06, "Dividiendo en bloques internos de 5 min")
    chunks = make_chunks(
        src, project.chunks_dir,
        chunk_duration=cfg.chunk_duration, overlap=cfg.overlap,
        audio_only=True, info=info,
    )
    write_json(
        project.work_dir + "/chunks.json",
        [c.to_dict() for c in chunks],
    )

    # --- 2. Transcripcion -> timestamps globales ---
    def tprog(frac, msg):
        _report(progress, 0.10 + frac * 0.45, msg)

    segments = transcribe_chunks(
        chunks,
        model_size=cfg.model_size, device=cfg.device,
        compute_type=cfg.compute_type, language=cfg.language,
        beam_size=cfg.beam_size, vad_filter=cfg.vad_filter,
        progress=tprog,
    )
    save_outputs(
        segments,
        project.transcript_global_json,
        project.transcript_txt,
        project.subtitles_srt,
    )

    result = PipelineResult(project=project, info=info, segments=segments)

    if not segments:
        _report(progress, 1.0, "Sin transcripcion utilizable")
        return result

    # --- 2.5 Deteccion de escenas (opcional, PySceneDetect) ---
    scene_cuts: list[float] = []
    if cfg.scene_detect:
        _report(progress, 0.56, "Detectando cambios de escena")
        from . import scene_detect as sd
        if sd.available():
            scenes = sd.detect_scenes(src, threshold=cfg.scene_threshold)
            scene_cuts = sd.scenes_to_cuts(scenes)
            project.meta["num_scenes"] = len(scenes)
            write_json(project.work_dir + "/scenes.json",
                       {"scenes": scenes, "cuts": scene_cuts})
        else:
            project.meta["scene_detect_warning"] = (
                "PySceneDetect/opencv no instalados; se omitio."
            )

    # --- 3. Seleccion de clips (ranking global) ---
    _report(progress, 0.58, "Seleccionando mejores momentos")
    clips = select_clips(
        segments,
        max_duration=cfg.clip_max, min_duration=cfg.clip_min,
        merge_gap=cfg.merge_gap, min_score=cfg.min_score,
        max_clips=cfg.max_clips,
        scene_cuts=scene_cuts or None,
        scene_snap_tolerance=cfg.scene_snap_tolerance,
    )
    result.clips = clips
    write_json(
        project.work_dir + "/clips_plan.json",
        [c.to_dict() for c in clips],
    )

    # --- 4. Exportar clips verticales ---
    if cfg.make_clips and clips:
        def cprog(frac, msg):
            _report(progress, 0.60 + frac * 0.25, msg)
        result.exported_clips = export_clips(
            src, clips, segments, project.clips_dir,
            width=cfg.width, height=cfg.height, fps=cfg.fps,
            crf=cfg.crf, preset=cfg.preset, burn_subs=cfg.burn_subtitles,
            progress=cprog,
        )

    # --- 5. Resumen 7 min ---
    if cfg.make_summary:
        _report(progress, 0.86, "Construyendo resumen de ~7 min")
        parts = build_summary(
            segments,
            target_duration=cfg.summary_target,
            tolerance=cfg.summary_tolerance,
            merge_gap=cfg.merge_gap,
            scene_cuts=scene_cuts or None,
            scene_snap_tolerance=cfg.scene_snap_tolerance,
        )
        result.summary_parts = parts
        if parts:
            def sprog(frac, msg):
                _report(progress, 0.88 + frac * 0.11, msg)
            result.summary = export_summary(
                src, parts, segments, project.summary_dir,
                vertical=cfg.summary_vertical,
                width=cfg.width, height=cfg.height, fps=cfg.fps,
                crf=cfg.crf, preset=cfg.preset, progress=sprog,
            )
            result.summary["duration_sec"] = total_duration(parts)

    # --- guardar resumen del proyecto ---
    project.meta["num_segments"] = len(segments)
    project.meta["num_clips"] = len(result.exported_clips)
    project.save()

    _report(progress, 1.0, "Proceso completado")
    return result
