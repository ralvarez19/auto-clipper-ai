"""
clip_selector.py
Algoritmo inicial de scoring LOCAL (sin API externa) sobre la transcripcion
global. Detecta "momentos fuertes", los fusiona cuando estan cerca, evita
cortar frases por la mitad y produce un ranking global.

El resultado son objetos Clip con timestamps GLOBALES; el corte real lo hace
video_editor desde el video original.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, asdict
from typing import Optional

from .transcriber import Segment


# --------------------------------------------------------------------------
# Diccionarios de senales
# --------------------------------------------------------------------------
HIGH_KEYWORDS = [
    "error", "secreto", "problema", "solucion", "dinero", "cuidado",
    "atencion", "nadie te dice", "mira esto", "importante", "resultado",
    "historia", "increible", "truco", "estrategia", "consejo", "advertencia",
    "clave", "aprende", "evita", "gratis", "rapido", "facil", "nunca",
    "siempre", "descubri", "te muestro", "paso a paso", "antes", "despues",
    # ingles basico
    "mistake", "secret", "problem", "solution", "money", "warning",
    "important", "result", "story", "amazing", "trick", "strategy", "tip",
    "never", "always", "free", "how to", "before", "after",
]

QUESTION_WORDS = [
    "que", "como", "cuando", "donde", "por que", "porque", "cual", "quien",
    "what", "how", "when", "where", "why", "which", "who",
]

ADVICE_MARKERS = [
    "deberias", "tienes que", "te recomiendo", "lo mejor es", "asegurate",
    "recuerda", "no olvides", "el truco es", "la clave es",
    "you should", "you need", "make sure", "remember",
]

FILLER_MARKERS = [
    "este", "eh", "ehh", "mmm", "o sea", "bueno", "este...", "pues",
    "como les decia", "um", "uh", "like", "you know",
]

GREETING_MARKERS = [
    "hola", "buenos dias", "buenas tardes", "bienvenidos", "suscribete",
    "dale like", "no olvides suscribirte", "hello", "welcome", "subscribe",
    "smash that like",
]


def _norm(text: str) -> str:
    text = text.lower()
    text = "".join(
        c for c in unicodedata.normalize("NFD", text)
        if unicodedata.category(c) != "Mn"
    )
    return text


_SENT_END = re.compile(r"[.!?…]+[\"')\]]?\s*$")


def _ends_sentence(text: str) -> bool:
    return bool(_SENT_END.search(text.strip()))


def _starts_sentence(text: str) -> bool:
    t = text.strip()
    return bool(t) and (t[0].isupper() or t[0] in "¿¡")


@dataclass
class Moment:
    start: float
    end: float
    text: str
    score: float
    reasons: list[str] = field(default_factory=list)


@dataclass
class Clip:
    rank: int
    start: float
    end: float
    duration: float
    score: float
    text: str
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


# --------------------------------------------------------------------------
# Scoring por segmento
# --------------------------------------------------------------------------
def score_segment(seg: Segment) -> tuple[float, list[str]]:
    text = seg.text.strip()
    n = _norm(text)
    words = n.split()
    wc = len(words)
    duration = max(0.01, seg.end - seg.start)
    score = 0.0
    reasons: list[str] = []

    # --- Senales positivas ---
    kw_hits = [k for k in HIGH_KEYWORDS if k in n]
    if kw_hits:
        score += min(3.0, 0.9 * len(kw_hits))
        reasons.append("palabras_clave:" + ",".join(kw_hits[:3]))

    if "?" in text or any(n.startswith(q + " ") or f" {q} " in n
                          for q in QUESTION_WORDS):
        score += 1.0
        reasons.append("pregunta")

    if any(m in n for m in ADVICE_MARKERS):
        score += 1.2
        reasons.append("consejo")

    if ("antes" in n and "despues" in n) or ("before" in n and "after" in n):
        score += 1.0
        reasons.append("antes_despues")

    # numeros / cifras suelen marcar resultados concretos
    if re.search(r"\d", n):
        score += 0.4
        reasons.append("dato_numerico")

    # densidad de habla saludable (palabras por segundo)
    wps = wc / duration
    if 1.8 <= wps <= 4.5:
        score += 0.5
        reasons.append("ritmo_bueno")

    # frase completa
    if _ends_sentence(text) and wc >= 6:
        score += 0.5
        reasons.append("frase_completa")

    # --- Senales negativas ---
    if wc <= 3:
        score -= 1.0
        reasons.append("frase_corta")

    if any(g in n for g in GREETING_MARKERS):
        score -= 1.2
        reasons.append("saludo/cta")

    filler_hits = sum(n.count(f) for f in FILLER_MARKERS)
    if filler_hits >= 2:
        score -= 0.8
        reasons.append("relleno")

    # silencio / poca voz segun whisper
    if getattr(seg, "no_speech_prob", 0.0) > 0.6:
        score -= 1.5
        reasons.append("silencio")

    # confianza baja
    if getattr(seg, "avg_logprob", 0.0) and seg.avg_logprob < -1.1:
        score -= 0.5
        reasons.append("baja_confianza")

    return score, reasons


# --------------------------------------------------------------------------
# Fusion de momentos cercanos respetando frases
# --------------------------------------------------------------------------
def build_moments(
    segments: list[Segment],
    merge_gap: float = 2.5,
    min_score: float = 1.0,
) -> list[Moment]:
    """
    1) Puntua cada segmento.
    2) Marca los "semilla" (score>=min_score).
    3) Expande/fusiona segmentos contiguos mientras el hueco sea pequeno,
       extendiendo hasta cerrar frase (evita cortar a la mitad).
    """
    if not segments:
        return []

    scored = [(s, *score_segment(s)) for s in segments]
    moments: list[Moment] = []
    used = [False] * len(scored)

    for i, (seg, sc, reasons) in enumerate(scored):
        if used[i] or sc < min_score:
            continue

        start = seg.start
        end = seg.end
        texts = [seg.text]
        total = sc
        all_reasons = list(reasons)
        used[i] = True

        # expandir hacia adelante
        j = i + 1
        while j < len(scored):
            nseg, nsc, nreasons = scored[j]
            gap = nseg.start - end
            # seguimos si esta cerca, o si la frase aun no cierra
            if gap <= merge_gap or not _ends_sentence(texts[-1]):
                if gap > merge_gap * 2:  # hueco demasiado grande -> cortar
                    break
                end = nseg.end
                texts.append(nseg.text)
                total += max(0.0, nsc)
                all_reasons.extend(nreasons)
                used[j] = True
                j += 1
                # si ya cerro frase y el siguiente esta lejos, parar
                if _ends_sentence(nseg.text) and (
                    j >= len(scored) or scored[j][0].start - end > merge_gap
                ):
                    break
            else:
                break

        moments.append(
            Moment(
                start=round(start, 3),
                end=round(end, 3),
                text=" ".join(t.strip() for t in texts).strip(),
                score=round(total, 3),
                reasons=sorted(set(all_reasons)),
            )
        )

    moments.sort(key=lambda m: m.score, reverse=True)
    return moments


# --------------------------------------------------------------------------
# Construccion de clips finales (ranking global)
# --------------------------------------------------------------------------
def select_clips(
    segments: list[Segment],
    max_duration: float = 90.0,
    min_duration: float = 30.0,
    merge_gap: float = 2.5,
    min_score: float = 1.0,
    max_clips: int = 20,
    scene_cuts: Optional[list[float]] = None,
    scene_snap_tolerance: float = 1.0,
) -> list[Clip]:
    """
    Ranking global de los mejores momentos -> clips.
    - Ajusta cada momento a [min_duration, max_duration] respetando frases.
    - Si se dan 'scene_cuts' (cortes visuales de PySceneDetect), ajusta los
      limites del clip al cambio de escena mas cercano (sin romper frases ni
      exceder max_duration).
    - Evita solapamientos entre clips ya elegidos.
    """
    moments = build_moments(segments, merge_gap=merge_gap, min_score=min_score)

    # indices por tiempo para extender a frase completa
    seg_sorted = sorted(segments, key=lambda s: s.start)

    chosen: list[tuple[float, float]] = []
    clips: list[Clip] = []

    for m in moments:
        if len(clips) >= max_clips:
            break

        start, end = m.start, m.end
        dur = end - start

        # recortar si excede el maximo (mantener el inicio, cerrar en frase)
        if dur > max_duration:
            end = _trim_to_sentence(seg_sorted, start, start + max_duration)
            dur = end - start

        # extender si es muy corto (hacia frases vecinas)
        if dur < min_duration:
            start, end = _expand_to_min(
                seg_sorted, start, end, min_duration, max_duration
            )
            dur = end - start

        # ajustar limites a cambios de escena (PySceneDetect), si los hay
        if scene_cuts:
            snapped_start = _snap_scene(scene_cuts, start, scene_snap_tolerance,
                                        "back")
            snapped_end = _snap_scene(scene_cuts, end, scene_snap_tolerance,
                                      "forward")
            # respetar duracion maxima tras el ajuste
            if (snapped_end - snapped_start) <= max_duration and \
                    snapped_end > snapped_start:
                start, end = snapped_start, snapped_end
                dur = end - start

        # descartar si sigue siendo demasiado corto y no hay material
        if dur < min(min_duration * 0.6, 15.0):
            continue

        # evitar solapamiento con clips ya elegidos
        if _overlaps(chosen, start, end):
            continue

        chosen.append((start, end))
        text = _text_in_window(seg_sorted, start, end)
        clips.append(
            Clip(
                rank=0,
                start=round(start, 3),
                end=round(end, 3),
                duration=round(end - start, 3),
                score=m.score,
                text=text,
                reasons=m.reasons,
            )
        )

    # reordenar por score y numerar el ranking
    clips.sort(key=lambda c: c.score, reverse=True)
    for i, c in enumerate(clips, start=1):
        c.rank = i
    return clips


def _trim_to_sentence(segs: list[Segment], start: float, hard_end: float) -> float:
    """Devuelve el mejor fin <= hard_end que cierre una frase."""
    best = hard_end
    for s in segs:
        if s.end <= start:
            continue
        if s.end > hard_end:
            break
        if _ends_sentence(s.text):
            best = s.end
    return best


def _expand_to_min(
    segs: list[Segment], start: float, end: float,
    min_dur: float, max_dur: float,
) -> tuple[float, float]:
    """Extiende la ventana hacia adelante (y un poco hacia atras) hasta min_dur."""
    # adelante primero
    for s in segs:
        if s.start < end:
            continue
        if (s.end - start) > max_dur:
            break
        end = s.end
        if (end - start) >= min_dur and _ends_sentence(s.text):
            break
    # si aun corto, extender hacia atras hasta inicio de frase
    if (end - start) < min_dur:
        prev = [s for s in segs if s.end <= start]
        for s in reversed(prev):
            if (end - s.start) > max_dur:
                break
            start = s.start
            if (end - start) >= min_dur and _starts_sentence(s.text):
                break
    return start, end


def _overlaps(chosen: list[tuple[float, float]], start: float, end: float) -> bool:
    for cs, ce in chosen:
        if start < ce and end > cs:
            return True
    return False


def _text_in_window(segs: list[Segment], start: float, end: float) -> str:
    parts = [s.text.strip() for s in segs if s.start < end and s.end > start]
    text = " ".join(parts).strip()
    return text[:400]


def _snap_scene(cuts: list[float], t: float, tol: float, direction: str) -> float:
    """Ajusta 't' al corte de escena mas cercano (ver scene_detect.snap_time)."""
    from .scene_detect import snap_time
    return snap_time(cuts, t, tol, direction)
