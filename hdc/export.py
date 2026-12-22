"""Project -> Clone Hero .sng"""
from __future__ import annotations

import re
from pathlib import Path

from . import chartio, store


def safe_name(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|~\x00-\x1f]+', "_", s or "Song")
    s = re.sub(r"\s+", " ", s).strip().rstrip(". ")
    return s[:120] or "Song"


def file_name(proj) -> str:
    m = proj["meta"]
    base = f"{m.get('artist') or 'Unknown Artist'} - {m.get('title') or 'Untitled'}"
    return safe_name(base) + ".sng"


def export_sng(pid: str, out_dir: str | None = None, overwrite: bool = False) -> dict:
    proj = store.load(pid)
    pdir = store.project_dir(pid)
    out_dir = Path(out_dir or store.load_settings()["output_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / file_name(proj)
    if target.exists() and not overwrite:
        return {"exists": True, "path": str(target)}
    chart, _ = chartio.write_chart(proj["meta"], proj["beats"], proj["measures"], proj["notes"], proj.get("sections"))
    fields = chartio.song_ini_fields(proj["meta"], float(proj.get("duration") or 0))
    files = [("notes.chart", chart.encode("utf-8")),
             ("song.ogg", (pdir / "song.ogg").read_bytes()),
             ("drums.ogg", (pdir / "drums.ogg").read_bytes())]
    art = pdir / "album.jpg"
    if art.exists():
        files.append(("album.jpg", art.read_bytes()))
    chartio.write_sng(str(target), fields, files)
    # also keep a plain copy of the chart next to the project, handy for checking
    (pdir / "notes.chart").write_text(chart, "utf-8")
    import time
    proj = store.load(pid)
    proj["exported"] = {"path": str(target), "time": time.time()}
    store.save(pid, proj)
    return {"exists": False, "path": str(target), "notes": len(proj["notes"])}
