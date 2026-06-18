"""
subtitle_utils.py
Generacion de subtitulos SRT a partir de segmentos (start, end, text) en
segundos globales. Incluye troceado de lineas largas para mejor lectura en
vertical.
"""

from __future__ import annotations

import os
from typing import Iterable


def format_timestamp(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    ms = int(round((seconds - int(seconds)) * 1000))
    s = int(seconds) % 60
    m = (int(seconds) // 60) % 60
    h = int(seconds) // 3600
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _wrap(text: str, max_chars: int = 42) -> str:
    """Parte en max 2 lineas para que quepa bien en 9:16."""
    text = " ".join(text.split())
    if len(text) <= max_chars:
        return text
    words = text.split(" ")
    line1, line2 = [], []
    cur = line1
    for w in words:
        if cur is line1 and len(" ".join(line1 + [w])) > max_chars:
            cur = line2
        cur.append(w)
    return "\n".join(x for x in (" ".join(line1), " ".join(line2)) if x)


def write_srt(
    segments: Iterable[tuple[float, float, str]],
    path: str,
    offset: float = 0.0,
    max_chars: int = 42,
) -> str:
    """
    Escribe un archivo .srt.
    offset se resta a los tiempos (util para subtitulos relativos a un clip).
    """
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    lines = []
    idx = 1
    for start, end, text in segments:
        text = (text or "").strip()
        if not text:
            continue
        s = max(0.0, start - offset)
        e = max(s + 0.2, end - offset)
        lines.append(str(idx))
        lines.append(f"{format_timestamp(s)} --> {format_timestamp(e)}")
        lines.append(_wrap(text, max_chars))
        lines.append("")
        idx += 1

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


def srt_for_window(
    segments: list[tuple[float, float, str]],
    win_start: float,
    win_end: float,
    path: str,
    max_chars: int = 42,
) -> str:
    """
    Crea un .srt para una ventana [win_start, win_end] (un clip), con tiempos
    re-basados a 0 = inicio del clip. Recorta segmentos que excedan la ventana.
    """
    selected = []
    for s, e, t in segments:
        if e <= win_start or s >= win_end:
            continue
        cs = max(s, win_start)
        ce = min(e, win_end)
        if ce - cs < 0.15:
            continue
        selected.append((cs, ce, t))
    return write_srt(selected, path, offset=win_start, max_chars=max_chars)
