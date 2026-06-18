"""
project_manager.py
Gestiona la estructura de carpetas de cada proyecto/video y la persistencia
de metadatos en JSON (y opcionalmente SQLite).

Cada video ingerido genera un "proyecto" con esta estructura:

projects/<slug>/
    source/            video original (copia o descarga)
    chunks/            bloques internos de 5 min (temporales)
    audio/             wav extraidos
    work/              json intermedios (transcript_global, etc.)
outputs/<slug>/
    clips/             clip_001_score_92.mp4 ...
    summary/           resumen_7min.mp4 / .srt / .json
    transcript.txt
    subtitles.srt
    project.json       metadatos del proyecto
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import unicodedata
from dataclasses import dataclass, field, asdict
from typing import Any, Optional


def slugify(name: str) -> str:
    base = os.path.splitext(os.path.basename(name))[0]
    # quitar acentos/diacriticos para nombres de carpeta portables
    base = "".join(
        c for c in unicodedata.normalize("NFD", base)
        if unicodedata.category(c) != "Mn"
    )
    base = re.sub(r"[^A-Za-z0-9\-]+", "_", base).strip("_")
    base = base[:60] if base else "video"
    return base or "video"


@dataclass
class Project:
    name: str
    slug: str
    source_video: str
    root: str            # projects/<slug>
    out_root: str        # outputs/<slug>
    created_at: float = field(default_factory=time.time)
    meta: dict[str, Any] = field(default_factory=dict)

    # rutas derivadas ------------------------------------------------------
    @property
    def source_dir(self) -> str:
        return os.path.join(self.root, "source")

    @property
    def chunks_dir(self) -> str:
        return os.path.join(self.root, "chunks")

    @property
    def audio_dir(self) -> str:
        return os.path.join(self.root, "audio")

    @property
    def work_dir(self) -> str:
        return os.path.join(self.root, "work")

    @property
    def clips_dir(self) -> str:
        return os.path.join(self.out_root, "clips")

    @property
    def summary_dir(self) -> str:
        return os.path.join(self.out_root, "summary")

    @property
    def transcript_txt(self) -> str:
        return os.path.join(self.out_root, "transcript.txt")

    @property
    def subtitles_srt(self) -> str:
        return os.path.join(self.out_root, "subtitles.srt")

    @property
    def transcript_global_json(self) -> str:
        return os.path.join(self.work_dir, "transcript_global.json")

    @property
    def project_json(self) -> str:
        return os.path.join(self.out_root, "project.json")

    def ensure_dirs(self) -> None:
        for d in (
            self.source_dir, self.chunks_dir, self.audio_dir, self.work_dir,
            self.clips_dir, self.summary_dir,
        ):
            os.makedirs(d, exist_ok=True)

    def save(self) -> None:
        os.makedirs(self.out_root, exist_ok=True)
        data = asdict(self)
        with open(self.project_json, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def open_output_folder_command(self) -> str:
        """Comando PowerShell para abrir la carpeta de salida en Windows."""
        return f'explorer "{os.path.abspath(self.out_root)}"'


class ProjectManager:
    def __init__(self, base_dir: str):
        self.base_dir = base_dir
        self.projects_dir = os.path.join(base_dir, "projects")
        self.outputs_dir = os.path.join(base_dir, "outputs")
        os.makedirs(self.projects_dir, exist_ok=True)
        os.makedirs(self.outputs_dir, exist_ok=True)
        self.db_path = os.path.join(base_dir, "projects", "index.sqlite")
        self._init_db()

    def _init_db(self) -> None:
        try:
            con = sqlite3.connect(self.db_path)
            con.execute(
                """CREATE TABLE IF NOT EXISTS projects(
                       slug TEXT PRIMARY KEY,
                       name TEXT,
                       source_video TEXT,
                       created_at REAL
                   )"""
            )
            con.commit()
            con.close()
        except sqlite3.Error:
            # SQLite es opcional; si falla seguimos con JSON
            pass

    def create_project(self, source_video: str, display_name: Optional[str] = None) -> Project:
        name = display_name or os.path.basename(source_video)
        slug = slugify(name)

        # evitar colisiones
        candidate = slug
        i = 1
        while os.path.exists(os.path.join(self.projects_dir, candidate)):
            i += 1
            candidate = f"{slug}_{i}"
        slug = candidate

        proj = Project(
            name=name,
            slug=slug,
            source_video=source_video,
            root=os.path.join(self.projects_dir, slug),
            out_root=os.path.join(self.outputs_dir, slug),
        )
        proj.ensure_dirs()
        proj.save()
        self._register(proj)
        return proj

    def _register(self, proj: Project) -> None:
        try:
            con = sqlite3.connect(self.db_path)
            con.execute(
                "INSERT OR REPLACE INTO projects VALUES (?,?,?,?)",
                (proj.slug, proj.name, proj.source_video, proj.created_at),
            )
            con.commit()
            con.close()
        except sqlite3.Error:
            pass


def write_json(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def read_json(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)
