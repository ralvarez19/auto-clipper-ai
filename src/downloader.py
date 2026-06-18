"""
downloader.py
Ingesta de videos: descarga desde links autorizados (yt-dlp), copia de archivos
locales y descubrimiento de videos en una carpeta.

IMPORTANTE / SEGURIDAD:
- Solo procesa contenido propio o con permiso explicito.
- No intenta evadir DRM ni descargar contenido privado/protegido.
"""

from __future__ import annotations

import os
import shutil
from typing import Optional

ALLOWED_EXT = (".mp4", ".mov", ".mkv", ".webm")


class DownloadError(Exception):
    pass


def is_video_file(path: str, allowed=ALLOWED_EXT) -> bool:
    return os.path.splitext(path)[1].lower() in tuple(e.lower() for e in allowed)


def list_videos_in_folder(folder: str, allowed=ALLOWED_EXT) -> list[str]:
    if not os.path.isdir(folder):
        raise DownloadError(f"No es una carpeta valida: {folder}")
    found = []
    for entry in sorted(os.listdir(folder)):
        full = os.path.join(folder, entry)
        if os.path.isfile(full) and is_video_file(full, allowed):
            found.append(full)
    if not found:
        raise DownloadError(
            f"No se encontraron videos {allowed} en: {folder}"
        )
    return found


def copy_local(src: str, dst_dir: str, allowed=ALLOWED_EXT) -> str:
    if not os.path.isfile(src):
        raise DownloadError(f"No existe el archivo: {src}")
    if not is_video_file(src, allowed):
        raise DownloadError(
            f"Extension no soportada. Permitidas: {allowed}"
        )
    os.makedirs(dst_dir, exist_ok=True)
    dst = os.path.join(dst_dir, os.path.basename(src))
    if os.path.abspath(src) != os.path.abspath(dst):
        shutil.copy2(src, dst)
    return dst


def download_url(url: str, dst_dir: str) -> str:
    """
    Descarga un video con yt-dlp. Devuelve la ruta del archivo descargado.
    Lanza DownloadError con mensaje claro si yt-dlp no esta instalado o falla.
    """
    try:
        import yt_dlp  # import perezoso
    except ImportError as exc:
        raise DownloadError(
            "yt-dlp no esta instalado. Ejecuta: pip install yt-dlp"
        ) from exc

    os.makedirs(dst_dir, exist_ok=True)
    outtmpl = os.path.join(dst_dir, "%(title).80s.%(ext)s")

    ydl_opts = {
        "outtmpl": outtmpl,
        "format": "bv*+ba/b",          # mejor video+audio o mejor combinado
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "restrictfilenames": True,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            # ruta final tras post-proceso/merge
            path = ydl.prepare_filename(info)
            # si hubo merge a mp4 puede cambiar la extension
            if not os.path.isfile(path):
                base = os.path.splitext(path)[0]
                for ext in (".mp4", ".mkv", ".webm", ".mov"):
                    cand = base + ext
                    if os.path.isfile(cand):
                        path = cand
                        break
    except Exception as exc:  # noqa: BLE001 - yt-dlp lanza varios tipos
        raise DownloadError(
            "Fallo la descarga. Verifica que el link sea valido y que tengas "
            "permiso para descargar ese contenido (no se evade DRM ni se "
            f"descarga contenido privado).\nDetalle: {exc}"
        ) from exc

    if not os.path.isfile(path):
        raise DownloadError("La descarga termino pero no se encontro el archivo.")
    return path


def ingest(
    source: str,
    dst_dir: str,
    kind: Optional[str] = None,
    allowed=ALLOWED_EXT,
) -> list[str]:
    """
    Punto de entrada unico de ingesta.
    kind: "url" | "file" | "folder" | None (autodeteccion)
    Devuelve una lista de rutas de video listas para procesar.
    """
    source = source.strip().strip('"')
    if kind is None:
        if source.lower().startswith(("http://", "https://")):
            kind = "url"
        elif os.path.isdir(source):
            kind = "folder"
        else:
            kind = "file"

    if kind == "url":
        return [download_url(source, dst_dir)]
    if kind == "folder":
        return list_videos_in_folder(source, allowed)
    return [copy_local(source, dst_dir, allowed)]
