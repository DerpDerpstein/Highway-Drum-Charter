"""Clone Hero output: tempo map, notes.chart writer and the .sng (SNGPKG v1) package writer.

Notes inside a project are stored in seconds. The beat map is a list of beat times plus the
beat indices where measures start. On export every beat becomes 480 ticks; the tempo of each
beat comes from the gap to the next beat, and notes are converted to ticks through the *rounded*
tempo map that Clone Hero will actually use, so they land exactly where they were placed.
"""
from __future__ import annotations

import bisect
import os
import struct
from dataclasses import dataclass

RES = 480  # ticks per beat

# project lanes: 0 kick, 1 red (snare), 2 yellow, 3 blue, 4 green
CYMBAL_FLAG = {2: 66, 3: 67, 4: 68}


@dataclass
class TempoMap:
    ticks: list[int]      # tick of each tempo event
    bpm1000: list[int]    # tempo (BPM * 1000) from that tick on
    times: list[float]    # time (s) of each tempo event, computed from the rounded tempos
    ts: list[tuple[int, int]]  # (tick, numerator) time-signature events

    def tick_to_time(self, tick: float) -> float:
        i = max(0, bisect.bisect_right(self.ticks, tick) - 1)
        return self.times[i] + (tick - self.ticks[i]) / RES * 60000.0 / self.bpm1000[i]

    def time_to_tick(self, t: float) -> float:
        i = max(0, bisect.bisect_right(self.times, t) - 1)
        return self.ticks[i] + (t - self.times[i]) * self.bpm1000[i] / 60000.0 * RES


def chart_beats(beats: list[float], measure_starts: list[int]):
    """Return (beat_times, measure_start_indices) beginning exactly at t=0.

    The chart's tick 0 is time 0, so the gap before the first beat becomes a lead-in beat
    (merged into the next beat if it would be very short)."""
    b = [float(x) for x in beats]
    ms = sorted(set(int(i) for i in measure_starts))
    if len(b) < 2:
        raise ValueError("The beat map needs at least two beats")
    shift = 0
    if b[0] > 1e-4:
        p = b[1] - b[0]
        if b[0] < 0.25 * p:
            b[0] = 0.0  # merge a tiny lead-in into the first beat
        else:
            b.insert(0, 0.0)
            shift = 1
    else:
        b[0] = 0.0
    ms = [i + shift for i in ms]
    if not ms or ms[0] != 0:
        ms.insert(0, 0)
    return b, ms


def build_tempo_map(beats: list[float], measure_starts: list[int]) -> TempoMap:
    b, ms = chart_beats(beats, measure_starts)
    ticks, bpm, times = [], [], []
    t_acc = 0.0
    for i in range(len(b) - 1):
        dt = b[i + 1] - b[i]
        if dt <= 1e-4:
            continue
        v = int(round(60.0 / dt * 1000))
        v = max(1000, min(v, 9_999_000))
        tick = i * RES
        if not bpm or v != bpm[-1]:
            ticks.append(tick); bpm.append(v); times.append(t_acc)
        t_acc += 60000.0 / v  # one beat at the rounded tempo (v = BPM*1000)
    # time signatures
    ts = []
    for k, start in enumerate(ms):
        end = ms[k + 1] if k + 1 < len(ms) else None
        num = (end - start) if end is not None else (ts[-1][1] if ts else 4)
        num = max(1, min(num, 32))
        if not ts or ts[-1][1] != num:
            ts.append((start * RES, num))
    tm = TempoMap(ticks, bpm, times, ts)
    return tm


def write_chart(meta: dict, beats, measure_starts, notes, sections=None) -> tuple[str, TempoMap]:
    """notes: [{t, lane, cym}] -> (notes.chart text, tempo map)"""
    tm = build_tempo_map(beats, measure_starts)
    out = []
    out.append("[Song]\n{")
    def q(s):
        return '"' + str(s or "").replace('"', "'") + '"'
    out.append(f"  Name = {q(meta.get('title'))}")
    out.append(f"  Artist = {q(meta.get('artist'))}")
    out.append(f"  Charter = {q(meta.get('charter') or 'Highway Drum Charter')}")
    out.append(f"  Album = {q(meta.get('album'))}")
    out.append(f"  Year = {q(', ' + str(meta['year']) if meta.get('year') else '')}")
    out.append("  Offset = 0")
    out.append(f"  Resolution = {RES}")
    out.append("  Player2 = bass")
    out.append("  Difficulty = 0")
    out.append("  PreviewStart = 0")
    out.append("  PreviewEnd = 0")
    out.append(f"  Genre = {q(meta.get('genre') or 'rock')}")
    out.append('  MediaType = "cd"')
    out.append('  MusicStream = "song.ogg"')
    out.append('  DrumStream = "drums.ogg"')
    out.append("}")

    sync = []
    for tick, num in tm.ts:
        sync.append((tick, 0, f"TS {num}"))
    for tick, v in zip(tm.ticks, tm.bpm1000):
        sync.append((tick, 1, f"B {v}"))
    sync.sort()
    out.append("[SyncTrack]\n{")
    out += [f"  {t} = {s}" for t, _, s in sync]
    out.append("}")

    out.append("[Events]\n{")
    for sec in sorted(sections or [], key=lambda s: s["t"]):
        tick = int(round(tm.time_to_tick(sec["t"])))
        name = str(sec.get("name", "")).replace('"', "'")
        out.append(f'  {tick} = E "section {name}"')
    out.append("}")

    rows = []
    seen = set()
    for n in notes:
        tick = int(round(tm.time_to_tick(float(n["t"]))))
        lane = int(n["lane"])
        if lane < 0 or lane > 4 or (tick, lane) in seen:
            continue
        seen.add((tick, lane))
        rows.append((tick, lane))
        if n.get("cym") and lane in CYMBAL_FLAG:
            rows.append((tick, CYMBAL_FLAG[lane]))
    rows.sort()
    out.append("[ExpertDrums]\n{")
    out += [f"  {t} = N {v} 0" for t, v in rows]
    out.append("}")
    return "\n".join(out) + "\n", tm


def song_ini_fields(meta: dict, duration_s: float) -> dict:
    f = {
        "name": meta.get("title") or "Untitled",
        "artist": meta.get("artist") or "Unknown Artist",
        "album": meta.get("album") or "",
        "genre": meta.get("genre") or "rock",
        "year": str(meta.get("year") or ""),
        "charter": meta.get("charter") or "Highway Drum Charter",
        "song_length": str(int(duration_s * 1000)),
        "preview_start_time": str(int(float(meta.get("preview_start") or 0) * 1000)),
        "diff_drums": str(meta.get("diff_drums") or 4),
        "diff_drums_real": str(meta.get("diff_drums") or 4),
        "diff_guitar": "-1", "diff_bass": "-1", "diff_rhythm": "-1", "diff_keys": "-1",
        "diff_vocals": "-1", "diff_band": "-1",
        "pro_drums": "True",
        "five_lane_drums": "False",
        "delay": "0",
        "loading_phrase": "Charted with Highway Drum Charter",
    }
    return {k: v for k, v in f.items() if v != ""}


def song_ini_text(fields: dict) -> str:
    return "[song]\n" + "".join(f"{k} = {v}\n" for k, v in fields.items())


def write_sng(path: str, metadata: dict, files: list[tuple[str, bytes]]) -> None:
    """SNGPKG v1: header, metadata pairs, file index, then every file XOR-masked."""
    mask = os.urandom(16)
    pairs = [(k.encode("utf-8"), str(v).encode("utf-8")) for k, v in metadata.items() if k]
    meta_len = 8 + sum(8 + len(k) + len(v) for k, v in pairs)
    names = [n.encode("utf-8")[:255] for n, _ in files]
    idx_len = 8 + sum(17 + len(n) for n in names)
    data_start = 26 + 8 + meta_len + 8 + idx_len + 8
    head = bytearray()
    head += b"SNGPKG" + struct.pack("<I", 1) + mask
    head += struct.pack("<QQ", meta_len, len(pairs))
    for k, v in pairs:
        head += struct.pack("<i", len(k)) + k + struct.pack("<i", len(v)) + v
    head += struct.pack("<QQ", idx_len, len(files))
    off = data_start
    for n, (_, data) in zip(names, files):
        head += bytes([len(n)]) + n + struct.pack("<QQ", len(data), off)
        off += len(data)
    head += struct.pack("<Q", off - data_start)
    assert len(head) == data_start
    tmp = path + ".part"
    with open(tmp, "wb") as fh:
        fh.write(head)
        for _, data in files:
            fh.write(_xor(data, mask))
    os.replace(tmp, path)


def _xor(data: bytes, mask: bytes) -> bytes:
    import numpy as np
    a = np.frombuffer(data, dtype=np.uint8)
    key = np.frombuffer(bytes(mask[i & 15] ^ (i & 255) for i in range(256)), dtype=np.uint8)
    reps = -(-len(a) // 256)
    return (a ^ np.tile(key, reps)[: len(a)]).tobytes()


def read_sng(path: str):
    """Small reader, used by the tests to check what we wrote."""
    import numpy as np
    raw = open(path, "rb").read()
    assert raw[:6] == b"SNGPKG"
    mask = raw[10:26]
    p = 26
    meta_len, count = struct.unpack_from("<QQ", raw, p)
    q = p + 16
    meta = {}
    for _ in range(count):
        (kl,) = struct.unpack_from("<i", raw, q); q += 4
        k = raw[q:q + kl].decode(); q += kl
        (vl,) = struct.unpack_from("<i", raw, q); q += 4
        v = raw[q:q + vl].decode(); q += vl
        meta[k] = v
    p = p + 8 + meta_len
    _, fcount = struct.unpack_from("<QQ", raw, p)
    q = p + 16
    files = {}
    for _ in range(fcount):
        nl = raw[q]; q += 1
        name = raw[q:q + nl].decode(); q += nl
        size, off = struct.unpack_from("<QQ", raw, q); q += 16
        files[name] = _xor(raw[off:off + size], mask)
    return meta, files
