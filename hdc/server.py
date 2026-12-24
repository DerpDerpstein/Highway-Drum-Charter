"""Local web server: the editor UI talks to this. Run: python -m hdc.server"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import shutil
import subprocess
import threading
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import export, store

PORT = int(os.environ.get("HDC_PORT", "47620"))
WEB = Path(__file__).resolve().parent.parent / "web"
app = FastAPI(title="Highway Drum Charter")
# changes whenever the app's code does, so a copy left running after an update can be spotted
VERSION = hashlib.md5(b"".join(p.read_bytes() for p in sorted(Path(__file__).parent.glob("*.py")))).hexdigest()[:12]


# ---------------------------------------------------------------- jobs (one at a time: one GPU)
class Job:
    def __init__(self, pid):
        self.pid = pid
        self.state = "queued"
        self.stage = "Waiting"
        self.progress = 0.0
        self.error = None
        self.lines = []
        self.started = None

    def step(self, name, frac):
        self.stage, self.progress = name, frac
        self.log(f"{time.strftime('%H:%M:%S')} {name}")

    def log(self, s):
        self.lines.append(s)
        self.lines = self.lines[-200:]

    def as_dict(self):
        return {"pid": self.pid, "state": self.state, "stage": self.stage, "progress": self.progress,
                "error": self.error, "log": self.lines[-30:],
                "elapsed": (time.time() - self.started) if self.started else 0}


JOBS: dict[str, Job] = {}
QUEUE: "queue.Queue[str]" = queue.Queue()


def worker():
    from . import pipeline
    while True:
        pid = QUEUE.get()
        job = JOBS[pid]
        job.state, job.started = "running", time.time()
        try:
            pipeline.process(pid, job)
            job.state = "done"
        except Exception as e:  # noqa
            job.state, job.error = "error", f"{type(e).__name__}: {e}"
            job.log(traceback.format_exc())
            try:
                p = store.load(pid)
                p["status"], p["error"] = "error", job.error
                store.save(pid, p)
            except Exception:
                pass


threading.Thread(target=worker, daemon=True).start()


def enqueue(pid):
    JOBS[pid] = Job(pid)
    QUEUE.put(pid)


# ---------------------------------------------------------------- API
@app.get("/api/version")
def version():
    return {"version": VERSION}


@app.get("/api/settings")
def get_settings():
    s = store.load_settings()
    try:
        import torch
        s["gpu"] = torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
    except Exception:
        s["gpu"] = None
    return s


@app.put("/api/settings")
def put_settings(s: dict = Body(...)):
    return store.save_settings(s)


@app.get("/api/projects")
def projects():
    return store.list_projects()


@app.post("/api/projects/upload")
async def upload(file: UploadFile = File(...)):
    from .pipeline import guess_from_name, read_tags
    name = os.path.basename(file.filename or "song.mp3")
    ext = os.path.splitext(name)[1].lower() or ".mp3"
    pid = store.new_project({}, {"kind": "file", "name": name, "file": "source" + ext})
    dest = store.project_dir(pid) / ("source" + ext)
    with open(dest, "wb") as fh:
        shutil.copyfileobj(file.file, fh)
    meta, art = read_tags(dest)
    guess = guess_from_name(name)
    p = store.load(pid)
    p["meta"].update({**guess, **meta})
    store.save(pid, p)
    if art:
        (store.project_dir(pid) / "album.jpg").write_bytes(art)
    enqueue(pid)
    return {"id": pid}


@app.post("/api/projects/stems")
async def upload_stems(full: UploadFile = File(...), band: UploadFile = File(...), drums: UploadFile = File(...),
                       title: str = Form(""), artist: str = Form(""), picture: UploadFile | None = File(None)):
    """Soundslice song: full mix (playthrough), drumless and drums only."""
    from . import stems
    from .pipeline import read_tags
    ups = {"full": full, "band": band, "drums": drums}
    names = {k: os.path.basename(u.filename or f"{k}.mp3") for k, u in ups.items()}
    files = {k: k + (os.path.splitext(n)[1].lower() or ".mp3") for k, n in names.items()}
    pid = store.new_project({}, {"kind": "stems", "names": names, "files": files})
    d = store.project_dir(pid)
    for k, u in ups.items():
        with open(d / files[k], "wb") as fh:
            shutil.copyfileobj(u.file, fh)
    if picture is not None and picture.filename:
        try:
            save_art(pid, picture)
        except HTTPException:
            store.delete_project(pid)
            raise
    meta, art = read_tags(d / files["full"])
    meta.pop("title", None)  # usually "Playthrough"
    typed = {k: v.strip() for k, v in (("title", title), ("artist", artist)) if v.strip()}
    p = store.load(pid)
    p["meta"].update({"title": stems.song_name(names.values()), **meta, **typed})
    store.save(pid, p)
    if art and not (d / "album.jpg").exists():
        (d / "album.jpg").write_bytes(art)
    enqueue(pid)
    return {"id": pid}


@app.post("/api/projects/youtube")
def youtube(body: dict = Body(...)):
    url = str(body.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(400, "Paste a full YouTube link")
    pid = store.new_project({}, {"kind": "youtube", "url": url})
    enqueue(pid)
    return {"id": pid}


@app.post("/api/projects/{pid}/rerun")
def rerun(pid: str):
    p = store.load(pid)
    p["status"], p["error"] = "processing", None
    store.save(pid, p)
    enqueue(pid)
    return {"ok": True}


@app.get("/api/jobs")
def jobs():
    return [j.as_dict() for j in JOBS.values() if j.state in ("queued", "running") or time.time() - (j.started or 0) < 600]


@app.get("/api/jobs/{pid}")
def job(pid: str):
    j = JOBS.get(pid)
    if not j:
        p = store.load(pid)
        return {"pid": pid, "state": "done" if p.get("status") == "ready" else ("error" if p.get("status") == "error" else "unknown"),
                "error": p.get("error"), "progress": 1.0 if p.get("status") == "ready" else 0, "stage": "", "log": []}
    return j.as_dict()


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    return store.load(pid)


@app.put("/api/projects/{pid}")
def put_project(pid: str, body: dict = Body(...)):
    p = store.load(pid)
    for k in ("notes", "beats", "measures", "meta", "sections", "sens"):
        if k in body:
            p[k] = body[k]
    store.save(pid, p)
    return {"ok": True, "saved": time.time()}


@app.post("/api/projects/{pid}/backup")
def backup(pid: str):
    store.backup(pid)
    return {"ok": True}


@app.delete("/api/projects/{pid}")
def delete(pid: str):
    store.delete_project(pid)
    return {"ok": True}


@app.post("/api/projects/{pid}/redetect")
def redetect(pid: str, body: dict = Body(...)):
    from . import pipeline
    return {"notes": pipeline.redetect(pid, body.get("sens") or {})}


@app.post("/api/projects/{pid}/export")
def do_export(pid: str, body: dict = Body(default={})):
    return export.export_sng(pid, body.get("out_dir"), bool(body.get("overwrite")))


def save_art(pid: str, file: UploadFile):
    """Any picture -> square 512 px album.jpg, which also goes into the exported .sng."""
    from .pipeline import _run, ffmpeg_exe
    d = store.project_dir(pid)
    tmp = d / ("art_upload" + os.path.splitext(os.path.basename(file.filename or ".jpg"))[1])
    new = d / "art_new.jpg"
    with open(tmp, "wb") as fh:
        shutil.copyfileobj(file.file, fh)
    try:
        _run([ffmpeg_exe(), "-v", "error", "-y", "-i", str(tmp), "-frames:v", "1", "-vf",
              "crop='min(iw,ih)':'min(iw,ih)',scale=512:512", str(new)])
        os.replace(new, d / "album.jpg")
    except (RuntimeError, OSError):
        raise HTTPException(400, "That picture couldn't be read. Try a JPG or PNG.")
    finally:
        tmp.unlink(missing_ok=True)
        new.unlink(missing_ok=True)


@app.post("/api/projects/{pid}/art")
async def set_art(pid: str, file: UploadFile = File(...)):
    save_art(pid, file)
    return {"ok": True}


@app.get("/api/projects/{pid}/file/{name}")
def project_file(pid: str, name: str):
    if name not in ("drums.ogg", "song.ogg", "album.jpg", "waveform.json", "notes.chart"):
        raise HTTPException(404)
    f = store.project_dir(pid) / name
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f, headers={"Cache-Control": "no-cache"})


@app.post("/api/open-folder")
def open_folder(body: dict = Body(...)):
    path = body.get("path") or store.load_settings()["output_dir"]
    if os.name == "nt" and os.path.exists(path):
        os.startfile(path)  # noqa
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/", StaticFiles(directory=str(WEB)), name="web")


# ---------------------------------------------------------------- a copy that is already running
def _ask(path):
    # no proxy: this is always our own PC
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(f"http://127.0.0.1:{PORT}{path}", timeout=3) as r:
        return json.loads(r.read())


def listening_pid(netstat: str, port: int):
    """Process id that listens on the port, from the output of Windows' netstat -ano."""
    for line in netstat.splitlines():
        f = line.split()
        # state is translated on non-English Windows; a listener's far end is always port 0
        if len(f) >= 5 and f[0].upper() == "TCP" and f[1].endswith(f":{port}") and f[2].endswith(":0") and f[-1].isdigit():
            return int(f[-1])
    return None


def clear_old_copy() -> bool:
    """True when this copy should start. An older copy left running after an update holds the
    port, so the new code would never be used: close it, unless it is busy charting."""
    try:
        if _ask("/openapi.json").get("info", {}).get("title") != app.title:
            raise ValueError
    except urllib.error.URLError as e:
        if not isinstance(e, urllib.error.HTTPError):
            return True  # nothing there
        print(f"Another program is using port {PORT}. Close it and start again.")
        return False
    except Exception:
        print(f"Another program is using port {PORT}. Close it and start again.")
        return False
    try:
        running = _ask("/api/version").get("version")
    except Exception:
        running = None  # from before versions existed
    if running == VERSION:
        print("Highway Drum Charter is already running. Opening it in your browser.")
        if os.environ.get("HDC_NO_BROWSER") != "1":
            webbrowser.open(f"http://localhost:{PORT}/")
        return False
    try:
        busy = any(j["state"] in ("queued", "running") for j in _ask("/api/jobs"))
    except Exception:
        busy = False
    if busy:
        print("An older copy is still charting a song. Let it finish, then start the app again.")
        return False
    if os.name == "nt":
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, errors="replace").stdout
        pid = listening_pid(out, PORT)
        if pid and pid != os.getpid():
            print("Closing the older copy that was still running...")
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
            for _ in range(20):
                time.sleep(0.25)
                try:
                    _ask("/api/jobs")
                except Exception:
                    return True
    print("An older copy of Highway Drum Charter is still running. Close its black window, then start again.")
    return False


def main():
    if not clear_old_copy():
        return
    import uvicorn
    if os.environ.get("HDC_NO_BROWSER") != "1":
        threading.Timer(1.5, lambda: webbrowser.open(f"http://localhost:{PORT}/")).start()
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
