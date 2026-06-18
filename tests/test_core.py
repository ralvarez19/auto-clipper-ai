"""
Tests de la logica pura (no requieren FFmpeg ni modelos).
Ejecutar:  python -m pytest tests/ -v   (o)   python tests/test_core.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.chunker import plan_chunks, Chunk
from src.transcriber import Segment
from src.clip_selector import (
    score_segment, build_moments, select_clips, _ends_sentence,
)
from src.summarizer import build_summary, total_duration
from src.subtitle_utils import format_timestamp
from src.project_manager import slugify
from src.scene_detect import snap_time, scenes_to_cuts


# --- chunking ---------------------------------------------------------------
def test_plan_chunks_overlap():
    ints = plan_chunks(duration=720, chunk_duration=300, overlap=15)
    # 0-300, 285-585, 570-720
    assert ints[0] == (0.0, 300.0)
    assert abs(ints[1][0] - 285.0) < 0.01
    assert ints[-1][1] == 720.0
    # solapamiento real de 15s
    assert abs(ints[0][1] - ints[1][0] - 15.0) < 0.01


def test_plan_chunks_short_video():
    ints = plan_chunks(duration=120, chunk_duration=300, overlap=15)
    assert ints == [(0.0, 120.0)]


def test_local_to_global():
    ch = Chunk(chunk_id=1, start_global=285.0, end_global=585.0,
               path="x", overlap_sec=15.0)
    assert ch.local_to_global(10.0) == 295.0
    assert ch.local_to_global(0.0) == 285.0


# --- scoring ----------------------------------------------------------------
def test_score_keywords_high():
    seg = Segment(0, 5, "El secreto para ganar dinero rapido es este truco",
                  chunk_id=0)
    score, reasons = score_segment(seg)
    assert score > 1.0
    assert any("palabras_clave" in r for r in reasons)


def test_score_greeting_low():
    seg = Segment(0, 4, "Hola a todos bienvenidos no olvides suscribirte",
                  chunk_id=0)
    score, reasons = score_segment(seg)
    assert "saludo/cta" in reasons


def test_ends_sentence():
    assert _ends_sentence("Esto es una frase completa.")
    assert not _ends_sentence("esto queda a la mitad")


# --- seleccion de clips -----------------------------------------------------
def _fake_segments():
    segs = []
    t = 0.0
    texts = [
        "El error mas comun que comete la gente es no planificar su dinero.",
        "Te voy a mostrar una estrategia importante paso a paso.",
        "Primero debes entender el problema, despues la solucion.",
        "Esto es increible y nadie te lo dice nunca.",
        "eh bueno este o sea pues nada",
        "El resultado final fue espectacular y muy claro.",
    ]
    for txt in texts:
        segs.append(Segment(t, t + 8, txt, chunk_id=0))
        t += 8
    return segs


def test_select_clips_basic():
    segs = _fake_segments()
    clips = select_clips(segs, max_duration=90, min_duration=10,
                         merge_gap=3, min_score=0.5, max_clips=5)
    assert len(clips) >= 1
    for c in clips:
        assert c.duration <= 90
        assert c.start < c.end
        assert c.rank >= 1


def test_summary_chronological():
    segs = _fake_segments()
    parts = build_summary(segs, target_duration=30, tolerance=10,
                          min_score=0.3)
    # orden cronologico
    for i in range(1, len(parts)):
        assert parts[i].start >= parts[i - 1].start
    assert total_duration(parts) >= 0


# --- utilidades -------------------------------------------------------------
def test_scene_snap():
    cuts = scenes_to_cuts([(0.0, 5.0), (5.0, 12.3), (12.3, 20.0)])
    assert cuts == [0.0, 5.0, 12.3, 20.0]
    # ajusta hacia atras dentro de tolerancia
    assert snap_time(cuts, 5.4, tolerance=1.0, direction="back") == 5.0
    # ajusta hacia adelante dentro de tolerancia
    assert snap_time(cuts, 11.6, tolerance=1.0, direction="forward") == 12.3
    # fuera de tolerancia -> sin cambios
    assert snap_time(cuts, 8.0, tolerance=1.0, direction="nearest") == 8.0
    # sin cortes -> sin cambios
    assert snap_time([], 3.0, tolerance=1.0) == 3.0


def test_select_clips_with_scene_cuts():
    segs = _fake_segments()
    cuts = [0.0, 16.0, 24.0, 48.0]
    clips = select_clips(segs, max_duration=90, min_duration=10,
                         merge_gap=3, min_score=0.5, max_clips=5,
                         scene_cuts=cuts, scene_snap_tolerance=2.0)
    assert len(clips) >= 1


def test_format_timestamp():
    assert format_timestamp(0) == "00:00:00,000"
    assert format_timestamp(3661.5) == "01:01:01,500"


def test_slugify():
    assert slugify("Mi Video Increíble!.mp4") == "Mi_Video_Increible"


if __name__ == "__main__":
    import traceback
    funcs = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    passed = 0
    for fn in funcs:
        try:
            fn()
            print(f"PASS  {fn.__name__}")
            passed += 1
        except Exception:
            print(f"FAIL  {fn.__name__}")
            traceback.print_exc()
    print(f"\n{passed}/{len(funcs)} tests OK")
    sys.exit(0 if passed == len(funcs) else 1)
