"""
scene_detect.py
Deteccion OPCIONAL de cambios visuales con PySceneDetect.

Uso en el pipeline:
- Se detectan los cortes de escena del video ORIGINAL (en segundos globales).
- Esos cortes se usan para "ajustar" los limites de cada clip/resumen al
  cambio visual mas cercano, de modo que los clips empiecen y terminen en un
  corte natural en lugar de a mitad de plano.

Si scenedetect/opencv no estan instalados, las funciones degradan con
elegancia (devuelven lista vacia) para que el resto del flujo siga funcionando.
"""

from __future__ import annotations

import bisect
from typing import Optional


class SceneDetectUnavailable(Exception):
    pass


def available() -> bool:
    try:
        import scenedetect  # noqa: F401
        return True
    except Exception:
        return False


def detect_scenes(
    video_path: str,
    threshold: float = 27.0,
    min_scene_len_sec: float = 1.0,
    downscale: Optional[int] = None,
) -> list[tuple[float, float]]:
    """
    Devuelve una lista de escenas [(start_sec, end_sec), ...] en segundos
    globales del video original. Lista vacia si la libreria no esta disponible
    o si no se detectan escenas.
    """
    try:
        from scenedetect import open_video, SceneManager
        from scenedetect.detectors import ContentDetector
    except Exception:
        return []

    try:
        video = open_video(video_path)
        fps = float(video.frame_rate or 30.0)
        min_len_frames = max(1, int(min_scene_len_sec * fps))

        sm = SceneManager()
        sm.add_detector(
            ContentDetector(threshold=threshold, min_scene_len=min_len_frames)
        )
        if downscale:
            try:
                sm.auto_downscale = False
                sm.downscale = downscale
            except Exception:
                pass

        sm.detect_scenes(video, show_progress=False)
        scene_list = sm.get_scene_list()
    except Exception:
        return []

    scenes: list[tuple[float, float]] = []
    for start, end in scene_list:
        scenes.append((float(start.get_seconds()), float(end.get_seconds())))
    return scenes


def scenes_to_cuts(scenes: list[tuple[float, float]]) -> list[float]:
    """Convierte la lista de escenas en una lista ordenada de puntos de corte."""
    cuts: set[float] = set()
    for s, e in scenes:
        cuts.add(round(s, 3))
        cuts.add(round(e, 3))
    return sorted(cuts)


def snap_time(cuts: list[float], t: float, tolerance: float,
              direction: str = "nearest") -> float:
    """
    Ajusta el tiempo 't' al corte de escena mas cercano dentro de 'tolerance'.
    direction: "nearest" | "back" (<=t) | "forward" (>=t)
    Si no hay corte dentro de la tolerancia, devuelve 't' sin cambios.
    """
    if not cuts:
        return t
    i = bisect.bisect_left(cuts, t)

    candidates = []
    if direction in ("nearest", "back") and i > 0:
        candidates.append(cuts[i - 1])
    if direction in ("nearest", "forward") and i < len(cuts):
        candidates.append(cuts[i])
    if direction == "back" and i < len(cuts) and cuts[i] == t:
        candidates.append(cuts[i])
    if direction == "forward" and i > 0 and cuts[i - 1] == t:
        candidates.append(cuts[i - 1])

    best = t
    best_d = tolerance + 1e-9
    for c in candidates:
        d = abs(c - t)
        if d <= tolerance and d < best_d:
            best = c
            best_d = d
    return best
