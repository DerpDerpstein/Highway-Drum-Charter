"""Turning model output into a chart: beat map clean-up, drum-hit picking, lane assignment and
grid snapping. Pure numpy so it can be re-run instantly when you change sensitivity."""
from __future__ import annotations

import numpy as np

FPS = 100  # ADTOF activation frame rate
# ADTOF classes, in model output order
CLASSES = ["kick", "snare", "tom", "hihat", "cymbal"]
DEFAULT_SENS = {"kick": 0.5, "snare": 0.5, "tom": 0.5, "hihat": 0.5, "cymbal": 0.5}
# ADTOF-pytorch's tuned thresholds (FRAME_RNN_THRESHOLDS); sensitivity 0.5 = these
BASE_THRESH = [0.22, 0.24, 0.32, 0.22, 0.30]


# ---------------------------------------------------------------- beat map
def clean_beats(beats, downbeats, duration, onsets=None):
    """Make the tracked beats into a usable beat map.

    * Stretches of steady tempo (a click track, or a tight drummer) are fitted with a straight
      line, so they become one exact tempo instead of jittery per-beat tempos.
    * Everything else is lightly smoothed and nudged onto nearby kick/snare hits, so songs
      played without a click keep following the band.
    * The map is extended to cover the whole song.
    Returns (beat_times, measure_start_indices, info)."""
    b = np.asarray(beats, dtype=float)
    b = b[np.concatenate([[True], np.diff(b) > 0.12])] if len(b) else b
    if len(b) < 8:
        # not enough beats: fall back to 120 BPM
        b = np.arange(0.0, max(duration, 4.0) + 0.5, 0.5)
        return list(b), list(range(0, len(b), 4)), {"mode": "fallback", "segments": []}

    # fix missed / doubled beats using the local median period
    b = _repair_gaps(b)

    if onsets is not None and len(onsets):
        b = _nudge_to_onsets(b, np.sort(np.asarray(onsets, dtype=float)))

    segs = _steady_segments(b)
    out = b.copy()
    covered = np.zeros(len(b), bool)
    for s, e in segs:
        idx = np.arange(s, e)
        k, c = np.polyfit(idx, b[s:e], 1)
        r = np.abs(b[s:e] - (k * idx + c))
        good = r < 0.03
        if good.sum() >= 8:
            k, c = np.polyfit(idx[good], b[s:e][good], 1)
        out[s:e] = k * idx + c
        covered[s:e] = True
    # smooth the rest with a short local-linear window
    free = np.where(~covered)[0]
    if len(free):
        sm = _local_linear(b, 3)
        out[free] = sm[free]
    out = np.maximum.accumulate(out)

    # extend backwards / forwards
    p0 = np.median(np.diff(out[:8]))
    pre = []
    t = out[0] - p0
    while t > 0.02:
        pre.append(t); t -= p0
    p1 = np.median(np.diff(out[-8:]))
    post = []
    t = out[-1] + p1
    while t < duration + 2 * p1:
        post.append(t); t += p1
    full = np.concatenate([np.array(pre[::-1]), out, np.array(post)])
    n_pre = len(pre)

    # measures from the downbeats
    measure_starts = _measures(full, np.asarray(downbeats, float), n_pre)
    steady = float(covered.mean())
    info = {
        "mode": "steady" if steady > 0.9 else ("mixed" if steady > 0.3 else "follows band"),
        "steady_fraction": round(steady, 3),
        "segments": [[float(out[s]), float(out[e - 1])] for s, e in segs],
        "bpm": round(60.0 / float(np.median(np.diff(out))), 2),
    }
    return [float(x) for x in full], measure_starts, info


def _repair_gaps(b):
    out = [b[0]]
    for i in range(1, len(b)):
        lo = max(0, i - 8)
        per = np.median(np.diff(b[lo:i + 1])) if i - lo >= 2 else b[i] - b[i - 1]
        gap = b[i] - out[-1]
        if gap < 0.55 * per:
            continue  # doubled beat
        n = int(round(gap / per))
        if n >= 2 and abs(gap / n - per) < 0.2 * per:
            for k in range(1, n):
                out.append(out[-1] + gap / n if k == 1 else out[-1] + gap / n)
        out.append(b[i])
    return np.asarray(out)


def _nudge_to_onsets(b, onsets, win=0.04):
    """Pull each beat toward a kick/snare hit within +-win seconds (half way)."""
    out = b.copy()
    j = np.searchsorted(onsets, b)
    for i in range(len(b)):
        best = None
        for k in (j[i] - 1, j[i]):
            if 0 <= k < len(onsets):
                d = onsets[k] - b[i]
                if abs(d) <= win and (best is None or abs(d) < abs(best)):
                    best = d
        if best is not None:
            out[i] = b[i] + 0.5 * best
    return out


def _steady_segments(b, min_len=16, max_res=0.022, max_std=0.009):
    """Greedy split of the beat list into stretches that fit a straight line well."""
    segs = []
    n = len(b)
    s = 0
    while s < n - min_len:
        e = s + min_len
        if not _fits(b, s, e, max_res, max_std):
            s += 1
            continue
        step = 8
        while e < n:
            e2 = min(n, e + step)
            if _fits(b, s, e2, max_res, max_std):
                e = e2
            else:
                # walk forward one beat at a time to find the exact end
                while e < n and _fits(b, s, e + 1, max_res, max_std):
                    e += 1
                break
        segs.append((s, e))
        s = e
    return _merge_segments(b, segs, max_res, max_std)


def _merge_segments(b, segs, max_res, max_std):
    """Join neighbouring steady stretches that share one tempo and phase (a song on a click
    whose tracking wobbled for a few beats), so the whole stretch becomes one exact tempo."""
    segs = list(segs)
    merged = True
    while merged and len(segs) > 1:
        merged = False
        for i in range(len(segs) - 1):
            (s1, e1), (s2, e2) = segs[i], segs[i + 1]
            if s2 - e1 > 16:
                continue
            idx = np.concatenate([np.arange(s1, e1), np.arange(s2, e2)])
            k, c = np.polyfit(idx, b[idx], 1)
            r = b[idx] - (k * idx + c)
            if np.percentile(np.abs(r), 95) < max_res and np.abs(r).max() < 0.05 and r.std() < max_std:
                segs[i:i + 2] = [(s1, e2)]
                merged = True
                break
    return segs


def _fits(b, s, e, max_res, max_std):
    idx = np.arange(s, e)
    k, c = np.polyfit(idx, b[s:e], 1)
    r = b[s:e] - (k * idx + c)
    return np.abs(r).max() < max_res and r.std() < max_std


def _local_linear(b, half):
    out = b.copy()
    n = len(b)
    for i in range(n):
        lo, hi = max(0, i - half), min(n, i + half + 1)
        idx = np.arange(lo, hi)
        k, c = np.polyfit(idx, b[lo:hi], 1)
        out[i] = k * i + c
    return out


def _measures(full, downbeats, n_pre):
    """Measure starts (beat indices) following the tracked downbeats, with a steady
    meter where the tracker is unsure."""
    n = len(full)
    if len(downbeats) < 2:
        return list(range(n_pre % 4, n, 4)) or [0]
    # map each downbeat to its nearest beat index
    idx = np.clip(np.searchsorted(full, downbeats), 1, n - 1)
    near = np.where(np.abs(full[idx - 1] - downbeats) < np.abs(full[idx] - downbeats), idx - 1, idx)
    near = np.unique(near)
    if len(near) < 2:
        return list(range(0, n, 4))
    gaps = np.diff(near)
    meter = int(np.bincount(gaps[(gaps > 1) & (gaps < 13)]).argmax()) if np.any((gaps > 1) & (gaps < 13)) else 4
    starts = []
    # before the first downbeat: whole measures back from it
    first = int(near[0])
    k = first
    while k - meter >= 0:
        k -= meter
    if k > 0:
        starts.append(0)
    starts += list(range(k, first, meter))
    # follow tracked downbeats; keep the meter when they drift or disappear
    cur = first
    di = 0
    while cur < n:
        starts.append(cur)
        nxt = cur + meter
        # a tracked downbeat that sits 1-2 beats off a regular bar line means a meter change
        while di < len(near) and near[di] <= cur:
            di += 1
        if di < len(near):
            cand = int(near[di])
            if cand != nxt and 2 <= cand - cur <= 12 and abs(cand - nxt) <= 2:
                # only accept if the next tracked downbeats agree with the new phase
                follow = near[di:di + 3]
                if len(follow) >= 2 and np.all(np.diff(follow) % meter == 0):
                    nxt = cand
        cur = nxt
    return sorted(set(int(x) for x in starts if 0 <= x < n))


# ---------------------------------------------------------------- drum hits
def pick_peaks(act, thresholds, fps=FPS, combine=0.02):
    """Madmom-style peak picking (same settings as ADTOF), returns list of onset-time arrays."""
    res = []
    T = act.shape[0]
    pre_avg, post_avg, pre_max, post_max = int(0.1 * fps), int(0.01 * fps), int(0.02 * fps), int(0.01 * fps)
    for c in range(act.shape[1]):
        x = act[:, c].astype(np.float64)
        th = thresholds[c]
        # moving average and moving max
        cs = np.concatenate([[0.0], np.cumsum(x)])
        lo = np.clip(np.arange(T) - pre_avg, 0, T)
        hi = np.clip(np.arange(T) + post_avg + 1, 0, T)
        avg = (cs[hi] - cs[lo]) / np.maximum(hi - lo, 1)
        from numpy.lib.stride_tricks import sliding_window_view
        pad = np.pad(x, (pre_max, post_max), constant_values=-np.inf)
        mx = sliding_window_view(pad, pre_max + post_max + 1).max(axis=1)
        peaks = np.where((x >= mx) & (x > avg) & (x >= th))[0]
        times = []
        last = -1e9
        for p in peaks:
            t = p / fps
            if t - last >= combine:
                times.append(t); last = t
        res.append(np.asarray(times))
    return res


def thresholds_from_sens(sens):
    """sensitivity 0..1 (0.5 = default). Higher finds more (quieter) hits."""
    out = []
    for name, base in zip(CLASSES, BASE_THRESH):
        s = float(sens.get(name, 0.5))
        # 0 -> base*2, 0.5 -> base, 1 -> base*0.35
        f = 2 ** ((0.5 - s) * 2) if s <= 0.5 else 1 - (s - 0.5) * 1.3
        out.append(float(np.clip(base * f, 0.03, 0.95)))
    return out


def tom_pitch(drums_mono, sr, times):
    """Rough pitch of each tom hit: strongest frequency 55-450 Hz, 15-120 ms after the onset."""
    out = []
    n = len(drums_mono)
    win = int(0.105 * sr)
    nfft = 1 << int(np.ceil(np.log2(win * 4)))
    freqs = np.fft.rfftfreq(nfft, 1 / sr)
    band = (freqs >= 55) & (freqs <= 450)
    w = np.hanning(win)
    for t in times:
        s = int((t + 0.015) * sr)
        seg = drums_mono[s:s + win]
        if len(seg) < win:
            seg = np.pad(seg, (0, win - len(seg)))
        spec = np.abs(np.fft.rfft(seg * w, nfft))
        out.append(float(freqs[band][np.argmax(spec[band])]) if s < n else 100.0)
    return np.asarray(out)


def split_toms(pitches):
    """Assign each tom hit to yellow (high), blue (mid) or green (floor) from its pitch."""
    if len(pitches) == 0:
        return np.zeros(0, int)
    lp = np.log2(np.maximum(pitches, 30))
    uniq = np.sort(lp)
    # 1-D k-means with k = 1..3, pick the smallest k whose clusters are well separated
    best = (np.full(len(lp), 1), 1)
    for k in (2, 3):
        if len(lp) < k * 2:
            break
        cent = np.quantile(uniq, np.linspace(0.15, 0.85, k))
        for _ in range(30):
            lab = np.argmin(np.abs(lp[:, None] - cent[None, :]), axis=1)
            for j in range(k):
                if np.any(lab == j):
                    cent[j] = lp[lab == j].mean()
        order = np.argsort(cent)
        cent = cent[order]
        lab = np.argsort(order)[np.argmin(np.abs(lp[:, None] - cent[None, :]), axis=1)]
        if np.min(np.diff(cent)) > 0.22 and all(np.sum(lab == j) >= 2 for j in range(k)):
            best = (lab, k)
    lab, k = best
    # lab 0 = lowest pitch. Map: k=1 -> blue... use high->yellow, low->green
    if k == 1:
        return np.full(len(lp), 2)  # single tom: lane 2 (yellow) - rack tom
    if k == 2:
        return np.where(lab == 1, 2, 4)  # high -> yellow, low -> green
    return np.array([4, 3, 2])[lab]  # low -> green, mid -> blue, high -> yellow


def cymbal_lanes(times, strengths, beat_period):
    """Split ADTOF's crash+ride class into ride (blue) and crash (green).
    Rides come in runs of evenly spaced hits; crashes stand alone or accent a run."""
    n = len(times)
    lanes = np.full(n, 4)
    if n == 0:
        return lanes
    i = 0
    while i < n:
        j = i
        while j + 1 < n and times[j + 1] - times[j] <= 1.05 * beat_period:
            j += 1
        if j - i + 1 >= 4:
            run = slice(i, j + 1)
            med = np.median(strengths[run])
            for k in range(i, j + 1):
                lanes[k] = 4 if strengths[k] > 1.6 * med and strengths[k] > 0.5 else 3
        i = j + 1
    return lanes


def build_notes(act, beats, drums_mono, sr, sens=None):
    """ADTOF activations -> raw notes [{t, lane, cym, s}] (not snapped)."""
    sens = {**DEFAULT_SENS, **(sens or {})}
    th = thresholds_from_sens(sens)
    picks = pick_peaks(act, th)
    beat_period = float(np.median(np.diff(beats))) if len(beats) > 2 else 0.5

    def strength(c, ts):
        idx = np.clip((np.asarray(ts) * FPS).round().astype(int), 0, act.shape[0] - 1)
        return act[idx, c]

    notes = []
    for t in picks[0]:
        notes.append({"t": float(t), "lane": 0, "cym": False})
    for t in picks[1]:
        notes.append({"t": float(t), "lane": 1, "cym": False})
    toms = picks[2]
    if len(toms):
        lanes = split_toms(tom_pitch(drums_mono, sr, toms))
        for t, l in zip(toms, lanes):
            notes.append({"t": float(t), "lane": int(l), "cym": False})
    for t in picks[3]:
        notes.append({"t": float(t), "lane": 2, "cym": True})
    cy = picks[4]
    if len(cy):
        lanes = cymbal_lanes(cy, strength(4, cy), beat_period)
        for t, l in zip(cy, lanes):
            notes.append({"t": float(t), "lane": int(l), "cym": True})
    return notes


# ---------------------------------------------------------------- snapping
GRIDS = [(4, 0.0), (2, 0.0), (3, 0.006), (6, 0.014), (8, 0.018)]  # (divisions per beat, penalty s)


def snap_notes(notes, beats):
    """Snap AI notes to the beat grid. Each beat picks the grid (16ths, triplets, 32nds...)
    that explains its hits best; then lane clashes are resolved."""
    b = np.asarray(beats)
    if len(b) < 2 or not notes:
        return notes
    ts = np.array([n["t"] for n in notes])
    bi = np.clip(np.searchsorted(b, ts, side="right") - 1, 0, len(b) - 2)
    out = []
    for k in np.unique(bi):
        sel = np.where(bi == k)[0]
        t0, t1 = b[k], b[k + 1]
        per = t1 - t0
        frac = (ts[sel] - t0) / per
        best = None
        for div, pen in GRIDS:
            q = np.round(frac * div) / div
            err = np.abs(frac - q) * per
            cost = err.sum() + pen * len(sel)
            if best is None or cost < best[0] - 1e-9:
                best = (cost, q)
        q = best[1]
        for i, qq in zip(sel, q):
            n = dict(notes[i])
            n["t"] = float(t0 + qq * per)
            out.append(n)
    return dedupe(out)


def dedupe(notes):
    """One note per lane per moment; hi-hat under a crash is dropped (bleed)."""
    notes = sorted(notes, key=lambda n: (round(n["t"], 3), n["lane"]))
    out = []
    by_time = {}
    for n in notes:
        key = (round(n["t"], 3), n["lane"])
        if key in by_time:
            # prefer cymbal flag if either says cymbal on yellow/blue/green
            continue
        by_time[key] = n
        out.append(n)
    final = []
    groups = {}
    for n in out:
        groups.setdefault(round(n["t"], 3), []).append(n)
    for t, g in groups.items():
        lanes = {n["lane"]: n for n in g}
        has_crash = 4 in lanes and lanes[4]["cym"]
        has_ride = 3 in lanes and lanes[3]["cym"]
        for n in g:
            if n["lane"] == 2 and n["cym"] and (has_crash or has_ride) and len([x for x in g if x["cym"]]) >= 2:
                continue
            final.append(n)
    final.sort(key=lambda n: (n["t"], n["lane"]))
    return [{"t": round(n["t"], 5), "lane": n["lane"], "cym": bool(n["cym"])} for n in final]


# ---------------------------------------------------------------- waveform
def peaks(x, sr, per_sec=200):
    """Peak envelope for drawing the waveform (0..1, uint8)."""
    hop = max(1, sr // per_sec)
    n = len(x) // hop
    if n == 0:
        return []
    a = np.abs(x[: n * hop]).reshape(n, hop).max(axis=1)
    m = np.quantile(a, 0.995) or 1.0
    return np.clip(a / m * 255, 0, 255).astype(np.uint8)
