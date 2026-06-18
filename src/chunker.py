"""
chunker.py
Division INTERNA del video en bloques de 5 minutos con solapamiento.

Puntos clave de la arquitectura:
- Los chunks son SOLO para procesar/analizar mejor, no para exportar.
- Cada chunk conoce su start_global/end_global respecto al video ORIGINAL.
- La conversion de timestamps locales -> globales se hace con local_to_global().
- Los clips/resumen finales se cortan SIEMPRE desde el video original.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, asdict
from typing import Optional

from . import media_utils


@dataclass
class Chunk:
    chunk_id: int
    start_global: float   # segundos en el video original
    end_global: float     # segundos en el video original
    path: str             # ruta del archivo de chunk (audio/video)
    overlap_sec: float    # solapamiento aplicado con el siguiente

    def to_dict(self) -> dict:
        return asdict(self)

    def local_to_global(self, local_ts: float) -> float:
        """Convierte un timestamp local del chunk a timestamp global."""
        return self.start_global + max(0.0, local_ts)


def plan_chunks(
    duration: float,
    chunk_duration: float = 300.0,
    overlap: float = 15.0,
) -> list[tuple[float, float]]:
    """
    Calcula los intervalos [start_global, end_global] de cada chunk.
    Cada chunk solapa 'overlap' segundos con el siguiente.
    """
    if duration <= 0:
        return []
    chunk_duration = max(10.0, float(chunk_duration))
    overlap = max(0.0, min(float(overlap), chunk_duration - 1))

    intervals: list[tuple[float, float]] = []
    step = chunk_duration - overlap
    start = 0.0
    while start < duration - 0.01:
        end = min(start + chunk_duration, duration)
        intervals.append((round(start, 3), round(end, 3)))
        if end >= duration:
            break
        start += step
    return intervals


def make_chunks(
    source_video: str,
    chunks_dir: str,
    chunk_duration: float = 300.0,
    overlap: float = 15.0,
    audio_only: bool = True,
    sample_rate: int = 16000,
    info: Optional[media_utils.MediaInfo] = None,
) -> list[Chunk]:
    """
    Crea los archivos de chunk en disco.
    audio_only=True (recomendado) extrae solo el audio de cada bloque, que es
    lo unico que necesita la transcripcion -> mas rapido y ligero.
    El video final NUNCA se corta desde estos chunks.
    """
    media_utils.check_ffmpeg()
    info = info or media_utils.probe(source_video)
    os.makedirs(chunks_dir, exist_ok=True)

    intervals = plan_chunks(info.duration, chunk_duration, overlap)
    chunks: list[Chunk] = []

    for i, (start, end) in enumerate(intervals):
        ext = "wav" if audio_only else "mp4"
        path = os.path.join(chunks_dir, f"chunk_{i:03d}.{ext}")
        seg_dur = max(0.05, end - start)

        if audio_only:
            media_utils.run(
                [
                    "ffmpeg", "-y",
                    "-ss", f"{start:.3f}", "-i", source_video,
                    "-t", f"{seg_dur:.3f}",
                    "-vn", "-ac", "1", "-ar", str(sample_rate),
                    "-c:a", "pcm_s16le", path,
                ],
                desc=f"chunk {i} (audio)",
            )
        else:
            media_utils.cut_segment(
                source_video, path, start, end, reencode=True
            )

        next_overlap = overlap if i < len(intervals) - 1 else 0.0
        chunks.append(
            Chunk(
                chunk_id=i,
                start_global=start,
                end_global=end,
                path=path,
                overlap_sec=round(next_overlap, 3),
            )
        )

    return chunks
