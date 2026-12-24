"""Projects on disk: <app>/Projects/<id>/project.json plus its audio, and app settings."""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path

APP_DIR = Path(os.environ.get("HDC_HOME") or Path(__file__).resolve().parent.parent)
PROJECTS = APP_DIR / "Projects"
SETTINGS = APP_DIR / "settings.json"

DEFAULT_SETTINGS = {
    "output_dir": str(APP_DIR / "Output"),
    "charter": "Highway Drum Charter",
    "tap_offset_ms": 0,
    "snap": "4",
    "speed": 1.0,
    "drums_volume": 1.0,
    "song_volume": 0.8,
    "metronome": False,
    "zoom": 1.0,
}


def load_settings():
    s = dict(DEFAULT_SETTINGS)
    try:
        s.update(json.loads(SETTINGS.read_text("utf-8")))
    except Exception:
        pass
    return s


def save_settings(s):
    cur = load_settings()
    cur.update({k: v for k, v in s.items() if k in DEFAULT_SETTINGS})
    SETTINGS.write_text(json.dumps(cur, indent=2), "utf-8")
    return cur


def project_dir(pid: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", pid or ""):
        raise ValueError("bad project id")
    return PROJECTS / pid


def new_project(meta: dict, source: dict) -> str:
    PROJECTS.mkdir(parents=True, exist_ok=True)
    pid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    project_dir(pid).mkdir(parents=True)
    proj = {
        "version": 1,
        "id": pid,
        "created": time.time(),
        "status": "processing",
        "meta": {"title": "", "artist": "", "album": "", "year": "", "genre": "rock",
                 "charter": load_settings().get("charter") or "Highway Drum Charter", "preview_start": 0, **meta},
        "source": source,
        "beats": [],
        "measures": [],
        "notes": [],
        "sections": [],
    }
    save(pid, proj)
    return pid


def load(pid: str) -> dict:
    return json.loads((project_dir(pid) / "project.json").read_text("utf-8"))


def save(pid: str, proj: dict):
    p = project_dir(pid) / "project.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(proj), "utf-8")
    os.replace(tmp, p)
    # keep a few rolling backups of the chart so a bad edit can be undone after a restart
    proj["saved"] = time.time()


def backup(pid: str):
    d = project_dir(pid)
    src = d / "project.json"
    if not src.exists():
        return
    bdir = d / "backups"
    bdir.mkdir(exist_ok=True)
    shutil.copy2(src, bdir / time.strftime("project-%Y%m%d-%H%M%S.json"))
    olds = sorted(bdir.glob("project-*.json"))
    for o in olds[:-20]:
        o.unlink(missing_ok=True)


def list_projects():
    out = []
    if not PROJECTS.exists():
        return out
    for d in PROJECTS.iterdir():
        f = d / "project.json"
        if not f.exists():
            continue
        try:
            p = json.loads(f.read_text("utf-8"))
        except Exception:
            continue
        out.append({
            "id": p["id"], "title": p["meta"].get("title"), "artist": p["meta"].get("artist"),
            "status": p.get("status"), "created": p.get("created"), "duration": p.get("duration"),
            "notes": len(p.get("notes") or []), "art": (d / "album.jpg").stat().st_mtime if (d / "album.jpg").exists() else 0,
            "exported": p.get("exported"), "error": p.get("error"),
            "kind": (p.get("source") or {}).get("kind"),
        })
    out.sort(key=lambda x: x.get("created") or 0, reverse=True)
    return out


def delete_project(pid: str):
    shutil.rmtree(project_dir(pid), ignore_errors=True)
