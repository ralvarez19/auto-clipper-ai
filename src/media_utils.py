"""
media_utils.py
Utilidades alrededor de FFmpeg / FFprobe: sondear metadatos, extraer audio,
cortar segmentos y exportar en formato vertical 9:16.

Todo el manejo de errores intenta ser explicito para que la primera version
funcione de inicio a fin incluso si algo falla en un paso intermedio.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Optional


class MediaError(Exception):
    """Error generico al procesar medios con FFmpeg/FFprobe."""


def _which(name: str) -> Optional[str]:
    return shutil.which(name)


def check_ffmpeg() -> None:
    """Valida que ffmpeg y ffprobe esten disponibles en el PATH."""
    missing = [b for b in ("ffmpeg", "ffprobe") if _which(b) is None]
    if missing:
        raise MediaError(
            "No se encontraron en el PATH: "
            + ", ".join(missing)
            + ". Instala FFmpeg y reinicia la terminal. Ver README.md"
        )


def run(cmd: list[str], desc: str = "") -> str:
    """Ejecuta un comando y devuelve stdout. Lanza MediaError si falla."""
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise MediaError(f"Comando no encontrado: {cmd[0]}") from exc

    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-8:]
        raise MediaError(
            f"Fallo {desc or cmd[0]} (codigo {proc.returncode}):\n"
            + "\n".join(tail)
        )
    return proc.stdout


@dataclass
class MediaInfo:
    path: str
    duration: float          # segundos
    width: int
    height: int
    fps: float
    has_audio: bool


def probe(path: str) -> MediaInfo:
    """Obtiene metadatos del video con ffprobe."""
    if not os.path.isfile(path):
        raise MediaError(f"No existe el archivo: {path}")

    out = run(
        [
            "ffprobe", "-v", "error", "-print_format", "json",
            "-show_format", "-show_streams", path,
        ],
        desc="ffprobe",
    )
    data = json.loads(out)

    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)

    if v is None:
        raise MediaError(f"El archivo no tiene pista de video: {path}")

    # Duracion: preferir format.duration, caer al stream
    duration = 0.0
    try:
        duration = float(data.get("format", {}).get("duration", 0.0))
    except (TypeError, ValueError):
        duration = 0.0
    if duration <= 0:
        try:
            duration = float(v.get("duration", 0.0))
        except (TypeError, ValueError):
            duration = 0.0

    width = int(v.get("width", 0) or 0)
    height = int(v.get("height", 0) or 0)

    fps = 30.0
    rate = v.get("avg_frame_rate") or v.get("r_frame_rate") or "30/1"
    try:
        num, den = rate.split("/")
        den_f = float(den)
        fps = float(num) / den_f if den_f else 30.0
    except (ValueError, ZeroDivisionError):
        fps = 30.0

    return MediaInfo(
        path=path,
        duration=duration,
        width=width,
        height=height,
        fps=fps or 30.0,
        has_audio=a is not None,
    )


def extract_audio(src: str, dst_wav: str, sample_rate: int = 16000) -> str:
    """Extrae audio mono a WAV 16kHz (ideal para whisper)."""
    check_ffmpeg()
    os.makedirs(os.path.dirname(dst_wav) or ".", exist_ok=True)
    run(
        [
            "ffmpeg", "-y", "-i", src,
            "-vn", "-ac", "1", "-ar", str(sample_rate),
            "-c:a", "pcm_s16le", dst_wav,
        ],
        desc="extraccion de audio",
    )
    return dst_wav


def cut_segment(
    src: str,
    dst: str,
    start: float,
    end: float,
    reencode: bool = True,
    crf: int = 20,
    preset: str = "veryfast",
    vcodec: str = "libx264",
    acodec: str = "aac",
) -> str:
    """
    Corta [start, end] del video original.
    reencode=True garantiza cortes exactos (recomendado para clips).
    """
    check_ffmpeg()
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    duration = max(0.05, end - start)

    if reencode:
        cmd = [
            "ffmpeg", "-y",
            "-ss", f"{start:.3f}", "-i", src, "-t", f"{duration:.3f}",
            "-c:v", vcodec, "-crf", str(crf), "-preset", preset,
            "-c:a", acodec, "-movflags", "+faststart",
            dst,
        ]
    else:
        # corte rapido sin reencode (puede no ser exacto al frame)
        cmd = [
            "ffmpeg", "-y",
            "-ss", f"{start:.3f}", "-i", src, "-t", f"{duration:.3f}",
            "-c", "copy", "-movflags", "+faststart",
            dst,
        ]
    run(cmd, desc="corte de segmento")
    return dst


def to_vertical(
    src: str,
    dst: str,
    width: int = 1080,
    height: int = 1920,
    subtitles_path: Optional[str] = None,
    crf: int = 20,
    preset: str = "veryfast",
    fps: int = 30,
    vcodec: str = "libx264",
    acodec: str = "aac",
) -> str:
    """
    Convierte a vertical 9:16 (escala + recorte centrado tipo 'cover').
    Si subtitles_path se da, quema los subtitulos.
    """
    check_ffmpeg()
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)

    # cover: escalar manteniendo proporcion para llenar, luego recortar centrado
    vf = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height}"
    )
    if subtitles_path:
        vf += "," + _subtitles_filter(subtitles_path)

    cmd = [
        "ffmpeg", "-y", "-i", src,
        "-vf", vf,
        "-r", str(fps),
        "-c:v", vcodec, "-crf", str(crf), "-preset", preset,
        "-c:a", acodec, "-movflags", "+faststart",
        dst,
    ]
    run(cmd, desc="exportacion vertical")
    return dst


def burn_subtitles(
    src: str,
    dst: str,
    subtitles_path: str,
    crf: int = 20,
    preset: str = "veryfast",
    vcodec: str = "libx264",
    acodec: str = "aac",
) -> str:
    """Quema subtitulos sin cambiar la relacion de aspecto."""
    check_ffmpeg()
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-i", src,
        "-vf", _subtitles_filter(subtitles_path),
        "-c:v", vcodec, "-crf", str(crf), "-preset", preset,
        "-c:a", acodec, "-movflags", "+faststart",
        dst,
    ]
    run(cmd, desc="quemado de subtitulos")
    return dst


def concat_segments(src: str, segments: list[tuple[float, float]], dst: str,
                    crf: int = 20, preset: str = "veryfast",
                    vcodec: str = "libx264", acodec: str = "aac") -> str:
    """
    Concatena varios [start,end] del MISMO video original en un solo archivo,
    reencodificando para evitar problemas de timestamps. Usado por el resumen.
    """
    check_ffmpeg()
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    if not segments:
        raise MediaError("No hay segmentos para concatenar.")

    # Construir filtro complejo trim + concat
    parts = []
    inputs = []
    for i, (s, e) in enumerate(segments):
        e = max(s + 0.05, e)
        parts.append(
            f"[0:v]trim=start={s:.3f}:end={e:.3f},setpts=PTS-STARTPTS[v{i}];"
            f"[0:a]atrim=start={s:.3f}:end={e:.3f},asetpts=PTS-STARTPTS[a{i}];"
        )
        inputs.append(f"[v{i}][a{i}]")
    filter_complex = (
        "".join(parts)
        + "".join(inputs)
        + f"concat=n={len(segments)}:v=1:a=1[outv][outa]"
    )

    cmd = [
        "ffmpeg", "-y", "-i", src,
        "-filter_complex", filter_complex,
        "-map", "[outv]", "-map", "[outa]",
        "-c:v", vcodec, "-crf", str(crf), "-preset", preset,
        "-c:a", acodec, "-movflags", "+faststart",
        dst,
    ]
    run(cmd, desc="concatenacion de segmentos (resumen)")
    return dst


def _subtitles_filter(subtitles_path: str) -> str:
    """
    Construye el filtro 'subtitles=' escapando la ruta para FFmpeg.
    En Windows hay que escapar ':' y '\\'.
    """
    p = subtitles_path.replace("\\", "/")
    # escapar los dos puntos de la unidad (C:) para el parser de filtros
    p = p.replace(":", "\\:")
    style = (
        "FontSize=14,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        "BorderStyle=1,Outline=2,Shadow=0,Alignment=2,MarginV=60"
    )
    return f"subtitles='{p}':force_style='{style}'"
