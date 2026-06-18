"""
transcriber.py
Transcripcion con faster-whisper, chunk por chunk, fusionando todo en un
transcript GLOBAL con timestamps respecto al video original.

Salidas:
- transcript_global.json : lista de segmentos {start, end, text, chunk_id}
- transcript.txt         : texto plano
- subtitles.srt          : subtitulos globales
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Callable, Optional

from .chunker import Chunk
from . import subtitle_utils


@dataclass
class Segment:
    start: float          # global, segundos
    end: float            # global, segundos
    text: str
    chunk_id: int
    avg_logprob: float = 0.0
    no_speech_prob: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


_MODEL_CACHE: dict = {}


def _load_model(model_size: str, device: str, compute_type: str):
    key = (model_size, device, compute_type)
    if key in _MODEL_CACHE:
        return _MODEL_CACHE[key]
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError(
            "faster-whisper no esta instalado. Ejecuta: "
            "pip install faster-whisper"
        ) from exc

    dev = device
    ctype = compute_type
    if device == "auto":
        dev = "cpu"
        try:
            import ctranslate2  # noqa: F401
            # deteccion best-effort de CUDA
            import torch  # type: ignore
            if torch.cuda.is_available():
                dev = "cuda"
        except Exception:
            dev = "cpu"
    if compute_type == "auto":
        ctype = "float16" if dev == "cuda" else "int8"

    model = WhisperModel(model_size, device=dev, compute_type=ctype)
    _MODEL_CACHE[key] = model
    return model


def transcribe_chunks(
    chunks: list[Chunk],
    model_size: str = "small",
    device: str = "auto",
    compute_type: str = "auto",
    language: str = "auto",
    beam_size: int = 5,
    vad_filter: bool = True,
    progress: Optional[Callable[[float, str], None]] = None,
) -> list[Segment]:
    """
    Transcribe cada chunk y convierte los timestamps locales a globales.
    Maneja el solapamiento descartando segmentos que empiezan dentro de la
    zona ya cubierta por el chunk anterior (evita duplicar frases).
    """
    model = _load_model(model_size, device, compute_type)
    lang = None if language in ("auto", "", None) else language

    all_segments: list[Segment] = []
    covered_until = 0.0  # hasta donde (global) ya tenemos texto

    for idx, ch in enumerate(chunks):
        if progress:
            progress(idx / max(1, len(chunks)),
                     f"Transcribiendo chunk {idx + 1}/{len(chunks)}")

        seg_iter, _info = model.transcribe(
            ch.path,
            language=lang,
            beam_size=beam_size,
            vad_filter=vad_filter,
            word_timestamps=False,
        )

        for s in seg_iter:
            g_start = ch.local_to_global(s.start)
            g_end = ch.local_to_global(s.end)
            text = (s.text or "").strip()
            if not text:
                continue
            # Evitar duplicar lo ya cubierto por el solapamiento.
            # Tolerancia de 0.4s para no perder frases legitimas.
            if g_start < covered_until - 0.4:
                continue
            all_segments.append(
                Segment(
                    start=round(g_start, 3),
                    end=round(g_end, 3),
                    text=text,
                    chunk_id=ch.chunk_id,
                    avg_logprob=getattr(s, "avg_logprob", 0.0) or 0.0,
                    no_speech_prob=getattr(s, "no_speech_prob", 0.0) or 0.0,
                )
            )
            covered_until = max(covered_until, g_end)

    all_segments.sort(key=lambda x: x.start)
    if progress:
        progress(1.0, "Transcripcion completada")
    return all_segments


def save_outputs(
    segments: list[Segment],
    transcript_global_json: str,
    transcript_txt: str,
    subtitles_srt: str,
) -> None:
    from .project_manager import write_json

    write_json(transcript_global_json, [s.to_dict() for s in segments])

    with open(transcript_txt, "w", encoding="utf-8") as f:
        f.write(" ".join(s.text for s in segments).strip() + "\n")

    subtitle_utils.write_srt(
        [(s.start, s.end, s.text) for s in segments], subtitles_srt
    )
