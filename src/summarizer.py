"""
summarizer.py
Construye el resumen de ~7 minutos seleccionando los mejores momentos globales
hasta aproximarse a la duracion objetivo, manteniendo el ORDEN CRONOLOGICO y
sin repetir segmentos.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict

from .transcriber import Segment
from .clip_selector import build_moments, Moment


@dataclass
class SummaryPart:
    start: float
    end: float
    text: str
    score: float

    def to_dict(self) -> dict:
        return asdict(self)


def build_summary(
    segments: list[Segment],
    target_duration: float = 420.0,
    tolerance: float = 30.0,
    merge_gap: float = 2.5,
    min_score: float = 0.5,
    max_part: float = 60.0,
    scene_cuts: list[float] | None = None,
    scene_snap_tolerance: float = 1.0,
) -> list[SummaryPart]:
    """
    1) Genera momentos puntuados.
    2) Los toma por score descendente hasta llenar ~target_duration.
    3) Reordena cronologicamente y fusiona partes adyacentes.
    Si se pasan 'scene_cuts', ajusta los limites de cada parte al cambio de
    escena mas cercano.
    """
    moments = build_moments(segments, merge_gap=merge_gap, min_score=min_score)
    if not moments:
        return []

    selected: list[Moment] = []
    chosen_ranges: list[tuple[float, float]] = []
    total = 0.0

    cuts = scene_cuts or []
    for m in moments:
        start, end = m.start, m.end
        # limitar partes muy largas
        if end - start > max_part:
            end = start + max_part
        # ajustar a cambios de escena si los hay
        if cuts:
            from .scene_detect import snap_time
            s2 = snap_time(cuts, start, scene_snap_tolerance, "back")
            e2 = snap_time(cuts, end, scene_snap_tolerance, "forward")
            if e2 > s2 and (e2 - s2) <= max_part + scene_snap_tolerance:
                start, end = s2, e2
        dur = end - start
        if dur < 3.0:
            continue
        # evitar solapar con lo ya elegido
        if any(start < ce and end > cs for cs, ce in chosen_ranges):
            continue
        if total + dur > target_duration + tolerance:
            # si todavia estamos lejos del objetivo aceptamos parcial
            if total < target_duration - tolerance:
                end = start + max(3.0, target_duration - total)
                dur = end - start
            else:
                continue
        selected.append(Moment(start, end, m.text, m.score, m.reasons))
        chosen_ranges.append((start, end))
        total += dur
        if total >= target_duration - tolerance:
            break

    # orden cronologico
    selected.sort(key=lambda x: x.start)

    # fusionar adyacentes (huecos chicos)
    merged: list[SummaryPart] = []
    for m in selected:
        if merged and m.start - merged[-1].end <= merge_gap:
            merged[-1].end = m.end
            merged[-1].text = (merged[-1].text + " " + m.text).strip()
            merged[-1].score = max(merged[-1].score, m.score)
        else:
            merged.append(SummaryPart(m.start, m.end, m.text, m.score))

    return merged


def total_duration(parts: list[SummaryPart]) -> float:
    return round(sum(p.end - p.start for p in parts), 2)
