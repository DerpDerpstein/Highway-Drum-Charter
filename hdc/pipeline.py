"""The AI side: get the audio, split it into drums / no-drums, track the beat, find drum hits."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

from . import analysis, stems, store

SR = 44100
_models = {}
_model_lock = threading.Lock()


def ffmpeg_exe() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def _run(cmd):
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    p = subprocess.run(cmd, capture_output=True, creationflags=flags)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.decode("utf-8", "replace")[-1500:])
    return p.stdout


def decode(path, sr=SR) -> np.ndarray:
    """Any audio file -> float32 [2, n]"""
    raw = _run([ffmpeg_exe(), "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "2", "-ar", str(sr), "-"])
    a = np.frombuffer(raw, dtype=np.float32).reshape(-1, 2).T
    return np.ascontiguousarray(a)


def encode_ogg(x: np.ndarray, out_path, sr=SR, quality=6):
    """float32 [2, n] -> Ogg Vorbis"""
    pcm = np.clip(x.T, -1, 1).astype(np.float32).tobytes()
    flags = 0x08000000 if os.name == "nt" else 0
    p = subprocess.run([ffmpeg_exe(), "-v", "error", "-y", "-f", "f32le", "-ac", "2", "-ar", str(sr), "-i", "-",
                        "-c:a", "libvorbis", "-q:a", str(quality), str(out_path)], input=pcm, capture_output=True,
                       creationflags=flags)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.decode("utf-8", "replace")[-1500:])


def device():
    import torch
    return "cuda" if torch.cuda.is_available() else "cpu"


def _get(name, loader):
    with _model_lock:
        if name not in _models:
            _models[name] = loader()
        return _models[name]


# ---------------------------------------------------------------- separation
def separate(mix: np.ndarray, progress=None):
    """Demucs htdemucs_ft -> (drums, backing) float32 [2, n]."""
    import torch
    from demucs.apply import apply_model
    from demucs.pretrained import get_model

    model = _get("demucs", lambda: get_model("htdemucs_ft"))
    dev = device()
    wav = torch.from_numpy(mix)
    ref = wav.mean(0)
    mean, std = ref.mean(), ref.std() + 1e-8
    wav = (wav - mean) / std
    with torch.no_grad():
        out = apply_model(model, wav[None], device=dev, shifts=1, split=True, overlap=0.25, progress=False)[0]
    out = out * std + mean
    names = list(model.sources)
    di = names.index("drums")
    drums = out[di].cpu().numpy().astype(np.float32)
    backing = sum(out[i] for i in range(len(names)) if i != di).cpu().numpy().astype(np.float32)
    return drums, backing


# ---------------------------------------------------------------- beats
def track_beats(mix: np.ndarray):
    from beat_this.inference import Audio2Beats
    a2b = _get("beat_this", lambda: Audio2Beats(checkpoint_path="final0", device=device(), dbn=False))
    beats, downbeats = a2b(mix.T.astype(np.float64), SR)
    return np.asarray(beats, float), np.asarray(downbeats, float)


# ---------------------------------------------------------------- drum transcription
def transcribe(drums: np.ndarray, work: Path):
    """ADTOF Frame-RNN on the drum stem -> activations [T, 5] at 100 fps."""
    import torch
    from adtof_pytorch import calculate_n_bins, create_frame_rnn_model, get_default_weights_path, \
        load_audio_for_model, load_pytorch_weights

    def load():
        m = create_frame_rnn_model(calculate_n_bins())
        m.eval()
        m = load_pytorch_weights(m, get_default_weights_path(), strict=False)
        return m.to(device())

    model = _get("adtof", load)
    wav = work / "_drums_tmp.wav"
    import soundfile as sf
    sf.write(str(wav), drums.T, SR, subtype="PCM_16")
    try:
        x = load_audio_for_model(str(wav)).to(device())
        with torch.no_grad():
            pred = model(x).cpu().numpy()[0]
    finally:
        try:
            wav.unlink()
        except OSError:
            pass
    return pred.astype(np.float32)


# ---------------------------------------------------------------- sources
def read_tags(path):
    meta = {}
    art = None
    try:
        import mutagen
        f = mutagen.File(str(path))
        if f is not None and f.tags is not None:
            tags = f.tags
            def g(*keys):
                for k in keys:
                    if k in tags:
                        v = tags[k]
                        v = v.text[0] if hasattr(v, "text") else (v[0] if isinstance(v, list) else v)
                        return str(v)
                return None
            meta["title"] = g("TIT2", "title", "\xa9nam")
            meta["artist"] = g("TPE1", "artist", "\xa9ART")
            meta["album"] = g("TALB", "album", "\xa9alb")
            y = g("TDRC", "date", "\xa9day")
            if y:
                m = re.search(r"\d{4}", y)
                meta["year"] = m.group(0) if m else None
            meta["genre"] = g("TCON", "genre", "\xa9gen")
            for k in list(tags.keys()):
                if k.startswith("APIC"):
                    art = tags[k].data
                    break
            if art is None and "covr" in tags:
                art = bytes(tags["covr"][0])
    except Exception:
        pass
    return {k: v for k, v in meta.items() if v}, art


def guess_from_name(name):
    stem = re.sub(r"\.[A-Za-z0-9]{2,4}$", "", name)
    stem = re.sub(r"\s*[\(\[](official|lyric|audio|video|hd|hq|remaster)[^\)\]]*[\)\]]", "", stem, flags=re.I)
    if " - " in stem:
        a, t = stem.split(" - ", 1)
        return {"artist": a.strip(), "title": t.strip()}
    return {"title": stem.strip()}


def download_youtube(url, work: Path, log):
    import yt_dlp
    opts = {
        "format": "bestaudio/best",
        "outtmpl": str(work / "source.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "writethumbnail": True,
        "ffmpeg_location": ffmpeg_exe(),
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    src = None
    thumb = None
    for p in work.iterdir():
        if p.name.startswith("source."):
            if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                thumb = p
            else:
                src = p
    if src is None:
        raise RuntimeError("YouTube download produced no audio file")
    meta = {}
    title = info.get("track") or info.get("title") or "YouTube song"
    artist = info.get("artist") or info.get("creator")
    if not artist:
        g = guess_from_name(info.get("title") or "")
        title, artist = g.get("title", title), g.get("artist") or info.get("uploader") or ""
        artist = re.sub(r"\s*-\s*Topic$", "", artist)
    meta.update({"title": title, "artist": artist, "album": info.get("album") or "",
                 "year": str(info.get("release_year") or "") or (info.get("upload_date") or "")[:4]})
    art = None
    if thumb is not None:
        art_path = work / "album.jpg"
        try:
            _run([ffmpeg_exe(), "-v", "error", "-y", "-i", str(thumb), "-vf",
                  "crop='min(iw,ih)':'min(iw,ih)',scale=512:512", str(art_path)])
            art = art_path.read_bytes()
        except Exception:
            art = None
        thumb.unlink(missing_ok=True)
    return src, meta, art


# ---------------------------------------------------------------- the whole thing
def process(project_id: str, job):
    """Runs every step for a new project. job.step(name, frac) reports progress."""
    pdir = store.project_dir(project_id)
    proj = store.load(project_id)
    src_info = proj["source"]
    if src_info["kind"] == "stems":
        return process_stems(project_id, proj, job)
    t_start = time.time()

    if src_info["kind"] == "youtube":
        job.step("Downloading from YouTube", 0.02)
        src, meta, art = download_youtube(src_info["url"], pdir, job.log)
        for k, v in meta.items():
            if v and not proj["meta"].get(k):
                proj["meta"][k] = v
        if art:
            (pdir / "album.jpg").write_bytes(art)
        src_info["file"] = src.name
        store.save(project_id, proj)
    src = pdir / src_info["file"]

    job.step("Reading audio", 0.06)
    mix = decode(src)
    duration = mix.shape[1] / SR
    proj["duration"] = duration

    job.step("Separating drums from the band (Demucs)", 0.1)
    drums, backing = separate(mix)
    job.step("Saving stems", 0.55)
    encode_ogg(drums, pdir / "drums.ogg")
    encode_ogg(backing, pdir / "song.ogg")

    job.step("Finding the beat", 0.62)
    beats, downbeats = track_beats(mix)

    job.step("Finding drum hits", 0.72)
    act = transcribe(drums, pdir)
    np.save(pdir / "activations.npy", act)

    job.step("Building the beat map", 0.85)
    drums_mono = drums.mean(0)
    sens = proj.get("sens") or dict(analysis.DEFAULT_SENS)
    th = analysis.thresholds_from_sens(sens)
    picks = analysis.pick_peaks(act, th)
    anchor = np.sort(np.concatenate([picks[0], picks[1]]))
    bt, ms, info = analysis.clean_beats(beats, downbeats, duration, anchor)
    proj["beats"] = bt
    proj["measures"] = ms
    proj["beat_info"] = info
    proj["raw_beats"] = [float(x) for x in beats]
    proj["raw_downbeats"] = [float(x) for x in downbeats]

    job.step("Charting notes", 0.92)
    raw = analysis.build_notes(act, bt, drums_mono, SR, sens)
    notes = analysis.snap_notes(raw, bt)
    proj["notes"] = notes
    proj["ai_notes"] = notes
    proj["sens"] = sens

    job.step("Drawing waveforms", 0.96)
    wf = {
        "per_sec": 200,
        "drums": analysis.peaks(drums_mono, SR).tolist(),
        "song": analysis.peaks(backing.mean(0), SR).tolist(),
    }
    (pdir / "waveform.json").write_text(json.dumps(wf))
    proj["status"] = "ready"
    proj["analysis_seconds"] = round(time.time() - t_start, 1)
    store.save(project_id, proj)
    job.step("Done", 1.0)


def process_stems(project_id: str, proj: dict, job):
    """A Soundslice song: full mix, drumless and drums only are already separate files, so
    line them up and chart straight from the real drum track."""
    t_start = time.time()
    pdir = store.project_dir(project_id)
    files = proj["source"]["files"]

    job.step("Reading the three tracks", 0.03)
    tracks = {k: decode(pdir / files[k]) for k in stems.ROLES}
    job.step("Lining up the three tracks", 0.12)
    tracks, report = stems.align(tracks)
    for s in report["notes"]:
        job.log(s)
    mix, drums, backing = tracks["full"], tracks["drums"], tracks["band"]
    duration = mix.shape[1] / SR
    proj["duration"] = duration

    job.step("Saving the tracks", 0.3)
    encode_ogg(drums, pdir / "drums.ogg")
    encode_ogg(backing, pdir / "song.ogg")

    job.step("Finding the beat", 0.5)
    beats, downbeats = track_beats(mix)

    job.step("Finding drum hits", 0.65)
    act = transcribe(drums, pdir)
    np.save(pdir / "activations.npy", act)

    job.step("Building the beat map", 0.82)
    sens = proj.get("sens") or dict(analysis.DEFAULT_SENS)
    picks = analysis.pick_peaks(act, analysis.thresholds_from_sens(sens))
    anchor = np.sort(stems.refine_times(np.concatenate([picks[0], picks[1]]), drums.mean(0)))
    bt, ms, info = analysis.clean_beats(beats, downbeats, duration, anchor)
    bt = stems.lock_to_hits(bt, info["segments"], anchor)
    bt, ms = stems.bridge_steady(bt, ms, info["segments"], beats, downbeats)
    proj.update(beats=bt, measures=ms, beat_info=info, raw_beats=[float(x) for x in beats],
                raw_downbeats=[float(x) for x in downbeats])

    job.step("Charting notes", 0.9)
    raw, found = stems.detect(act, float(np.median(np.diff(bt))), drums, SR, sens)
    notes = stems.snap(raw, bt)
    proj.update(notes=notes, ai_notes=notes, sens=sens, stems={**report, **found})

    job.step("Drawing waveforms", 0.96)
    wf = {
        "per_sec": 200,
        "drums": analysis.peaks(drums.mean(0), SR).tolist(),
        "song": analysis.peaks(backing.mean(0), SR).tolist(),
    }
    (pdir / "waveform.json").write_text(json.dumps(wf))
    proj["status"] = "ready"
    proj["analysis_seconds"] = round(time.time() - t_start, 1)
    store.save(project_id, proj)
    job.step("Done", 1.0)


def redetect(project_id: str, sens: dict):
    """Re-pick hits from saved activations with new sensitivity; returns snapped notes."""
    pdir = store.project_dir(project_id)
    proj = store.load(project_id)
    act = np.load(pdir / "activations.npy")
    if proj["source"]["kind"] == "stems":
        beat = float(np.median(np.diff(proj["beats"])))
        raw, _ = stems.detect(act, beat, decode(pdir / "drums.ogg"), SR, sens)
        return stems.snap(raw, proj["beats"])
    drums = decode(pdir / "drums.ogg").mean(0)
    raw = analysis.build_notes(act, proj["beats"], drums, SR, sens)
    return analysis.snap_notes(raw, proj["beats"])
