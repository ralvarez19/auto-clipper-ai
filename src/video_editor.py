"""
video_editor.py
Exportacion final de clips y resumen DESDE EL VIDEO ORIGINAL (no desde chunks).

- Clips: vertical 9:16 1080x1920 con subtitulos quemados.
- Resumen: concatena los mejores segmentos en orden; opcionalmente tambien
  en vertical.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable, Optional

from . import media_utils, subtitle_utils
from .clip_selector import Clip
from .summarizer import SummaryPart
from .transcriber import Segment
from .project_manager import write_json


@dataclass
class ExportedClip:
    rank: int
    filename: str
    path: str
    start: float
    end: float
    duration: float
    score: float
    text: str


def export_clips(
    source_video: str,
    clips: list[Clip],
    segments: list[Segment],
    clips_dir: str,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    crf: int = 20,
    preset: str = "veryfast",
    burn_subs: bool = True,
    vcodec: str = "libx264",
    acodec: str = "aac",
    progress: Optional[Callable[[float, str], None]] = None,
) -> list[ExportedClip]:
    """Genera clip_XXX_score_YY.mp4 vertical (con subtitulos opcionales)."""
    media_utils.check_ffmpeg()
    os.makedirs(clips_dir, exist_ok=True)
    seg_tuples = [(s.start, s.end, s.text) for s in segments]
    exported: list[ExportedClip] = []
    tmp_dir = os.path.join(clips_dir, "_tmp")
    os.makedirs(tmp_dir, exist_ok=True)

    for i, clip in enumerate(clips):
        if progress:
            progress(i / max(1, len(clips)),
                     f"Exportando clip {i + 1}/{len(clips)}")

        name = f"clip_{clip.rank:03d}_score_{int(round(clip.score * 10))}.mp4"
        out_path = os.path.join(clips_dir, name)

        # 1) cortar segmento exacto desde el original
        raw = os.path.join(tmp_dir, f"raw_{clip.rank:03d}.mp4")
        media_utils.cut_segment(
            source_video, raw, clip.start, clip.end,
            reencode=True, crf=crf, preset=preset, vcodec=vcodec, acodec=acodec,
        )

        # 2) subtitulos relativos al clip
        subs_path = None
        if burn_subs:
            subs_path = os.path.join(tmp_dir, f"clip_{clip.rank:03d}.srt")
            subtitle_utils.srt_for_window(
                seg_tuples, clip.start, clip.end, subs_path
            )

        # 3) vertical 9:16 (+ subs quemados)
        media_utils.to_vertical(
            raw, out_path, width=width, height=height,
            subtitles_path=subs_path, crf=crf, preset=preset, fps=fps,
            vcodec=vcodec, acodec=acodec,
        )

        try:
            os.remove(raw)
        except OSError:
            pass

        exported.append(
            ExportedClip(
                rank=clip.rank, filename=name, path=out_path,
                start=clip.start, end=clip.end, duration=clip.duration,
                score=clip.score, text=clip.text,
            )
        )

    # limpieza
    _safe_rmtree(tmp_dir)
    if progress:
        progress(1.0, "Clips exportados")
    return exported


def export_summary(
    source_video: str,
    parts: list[SummaryPart],
    segments: list[Segment],
    summary_dir: str,
    vertical: bool = False,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    crf: int = 20,
    preset: str = "veryfast",
    vcodec: str = "libx264",
    acodec: str = "aac",
    progress: Optional[Callable[[float, str], None]] = None,
) -> dict:
    """
    Exporta resumen_7min.mp4 / .srt / .json. Si vertical=True genera tambien
    resumen_7min_vertical.mp4.
    """
    media_utils.check_ffmpeg()
    os.makedirs(summary_dir, exist_ok=True)
    if not parts:
        raise media_utils.MediaError("No hay partes para el resumen.")

    if progress:
        progress(0.1, "Construyendo resumen")

    out_mp4 = os.path.join(summary_dir, "resumen_7min.mp4")
    out_srt = os.path.join(summary_dir, "resumen_7min.srt")
    out_json = os.path.join(summary_dir, "resumen_7min.json")

    seg_tuples = [(s.start, s.end, s.text) for s in segments]
    ranges = [(p.start, p.end) for p in parts]

    # 1) concatenar segmentos del original
    media_utils.concat_segments(
        source_video, ranges, out_mp4,
        crf=crf, preset=preset, vcodec=vcodec, acodec=acodec,
    )

    # 2) SRT re-basado al timeline del resumen
    _write_summary_srt(seg_tuples, parts, out_srt)

    # 3) metadata JSON
    write_json(out_json, {
        "target_parts": len(parts),
        "total_duration_sec": round(sum(e - s for s, e in ranges), 2),
        "parts": [p.to_dict() for p in parts],
    })

    result = {"mp4": out_mp4, "srt": out_srt, "json": out_json}

    # 4) version vertical opcional
    if vertical:
        if progress:
            progress(0.7, "Generando resumen vertical")
        out_vert = os.path.join(summary_dir, "resumen_7min_vertical.mp4")
        media_utils.to_vertical(
            out_mp4, out_vert, width=width, height=height,
            subtitles_path=out_srt, crf=crf, preset=preset, fps=fps,
            vcodec=vcodec, acodec=acodec,
        )
        result["mp4_vertical"] = out_vert

    if progress:
        progress(1.0, "Resumen exportado")
    return result


def _write_summary_srt(seg_tuples, parts: list[SummaryPart], path: str) -> None:
    """Construye un SRT cuyo tiempo 0 es el inicio del resumen concatenado."""
    out_segments: list[tuple[float, float, str]] = []
    cursor = 0.0  # posicion en el timeline del resumen
    for p in parts:
        for s, e, t in seg_tuples:
            if e <= p.start or s >= p.end:
                continue
            cs = max(s, p.start)
            ce = min(e, p.end)
            if ce - cs < 0.15:
                continue
            new_start = cursor + (cs - p.start)
            new_end = cursor + (ce - p.start)
            out_segments.append((new_start, new_end, t))
        cursor += (p.end - p.start)
    subtitle_utils.write_srt(out_segments, path)


def _safe_rmtree(path: str) -> None:
    import shutil
    try:
        shutil.rmtree(path)
    except OSError:
        pass
