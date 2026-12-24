"""Charting from three real tracks (Soundslice): full mix, drumless and drums only.

No AI separation is needed here: the drum track is the real thing. That makes three things
possible that a separated stem is too smeared for:

* The files are lined up to the sample, from the sync click at their start and, independently,
  by matching the drum track and the drumless track against the full mix.
* Quiet hits the drum AI was unsure about are checked against this song's own kit sounds.
* Toms are told apart in the stereo sides, where the centred kick and snare cancel out, and
  crash / ride by how fast each cymbal's top end dies away.
"""
from __future__ import annotations

import re

import numpy as np

from . import analysis

SR = 44100
ROLES = ("full", "band", "drums")
LABEL = {"full": "full mix", "band": "drumless", "drums": "drums only"}


# ---------------------------------------------------------------- file names
_ROLE_WORDS = [
    ("band", r"drum\s*-?less|(no|without|minus)\s+drums?|backing(\s+track)?"),
    ("drums", r"(isolated\s+)?drums?\s+only|only\s+drums?|isolated\s+drums?|drum\s+(track|stem)|drums?\s+solo"),
    ("full", r"play\s*-?\s*through|full\s+(mix|song|track)|with\s+drums"),
]


def _words(name: str) -> str:
    return re.sub(r"[_\s]+", " ", re.sub(r"\.[A-Za-z0-9]{2,4}$", "", name)).strip()


def guess_role(name: str):
    s = _words(name)
    for role, rx in _ROLE_WORDS:
        if re.search(rx, s, re.I):
            return role
    return None


def song_name(names) -> str:
    """Song title from the three file names: what is left without 'drums only', 'no click'..."""
    best = ""
    for n in names:
        s = _words(n)
        for _, rx in _ROLE_WORDS:
            s = re.sub(rx, " ", s, flags=re.I)
        s = re.sub(r"\b(no|with|without)\s+click\b", " ", s, flags=re.I)
        s = re.sub(r"[\(\[]\s*[\)\]]", " ", s)
        s = re.sub(r"\s+", " ", s).strip(" -–_.,")
        if len(s) > len(best):
            best = s
    return best


# ---------------------------------------------------------------- lining the files up
def find_click(x: np.ndarray, sr=SR, within=3.0):
    """Sample position of a short sync click at the very start of a file, or None.
    A click is a burst that comes out of silence and is over within about 30 ms."""
    m = np.abs(x[:, : int((within + 0.5) * sr)]).max(0)
    h = sr // 1000
    e = m[: len(m) // h * h].reshape(-1, h).max(1)  # 1 ms peaks
    if len(e) < 100 or e.max() < 1e-3:
        return None
    first = int(np.argmax(e > 0.02))
    if e[first] <= 0.02 or first > within * 1000:
        return None
    burst = e[first:first + 25].max()
    before = e[max(0, first - 20):max(0, first - 1)]
    after = np.median(e[first + 35:first + 95])
    if (len(before) and before.max() > 0.1 * burst) or after > 0.3 * burst:
        return None
    return first * h + int(np.argmax(m[first * h:(first + 25) * h]))


def _xcorr_peak(a, b, max_lag):
    """Lag (in samples) at which a, delayed, matches b best; plus the signed correlation."""
    n = len(a) + len(b)
    nfft = 1 << int(np.ceil(np.log2(n)))
    c = np.fft.irfft(np.fft.rfft(b, nfft) * np.conj(np.fft.rfft(a, nfft)), nfft)
    c = np.concatenate([c[-max_lag:], c[: max_lag + 1]])
    i = int(np.argmax(np.abs(c)))
    norm = np.sqrt(float((a ** 2).sum()) * float((b ** 2).sum())) + 1e-12
    return i - max_lag, float(c[i] / norm)


def click_lag(xa, ca, xb, cb, sr=SR):
    """Exact lag between two files that hold the same click (positions ca, cb)."""
    w = int(0.012 * sr)
    def cut(x, c):
        s = x.mean(0)
        s = np.pad(s, (w, w))
        return s[c: c + 2 * w]
    d, r = _xcorr_peak(cut(xa, ca), cut(xb, cb), w)
    return (cb - ca) + (d if abs(r) > 0.5 else 0)


def music_lag(part: np.ndarray, full: np.ndarray, skip: int, sr=SR, win=15.0, n_win=9, max_lag_s=8.0):
    """Line a stem up with the full mix by its sound. Looks at several places in the song and
    returns (lag, how many places agree, how many were tried, drift in samples)."""
    a, b = part.mean(0), full.mean(0)
    # a gentle high-pass (difference) keeps the bass from blurring the match
    a, b = np.diff(a), np.diff(b)
    L, ml = int(win * sr), int(max_lag_s * sr)
    n = min(len(a), len(b))
    lags = []
    for s in np.linspace(skip, max(skip, n - L - 1), n_win).astype(int):
        seg = a[s:s + L]
        if len(seg) < sr or np.sqrt((seg ** 2).mean()) < 1e-5:
            continue
        lo = max(0, s - ml)
        d, _ = _xcorr_peak(seg, b[lo:s + L + ml], 2 * ml)
        lags.append((s, d + lo - s))
    if not lags:
        return None, 0, 0, 0
    v = np.array([l for _, l in lags])
    tol = int(0.012 * sr)
    votes = np.array([(np.abs(v - x) <= tol).sum() for x in v])
    good = np.abs(v - v[votes.argmax()]) <= tol
    g = v[good]
    return int(np.median(g)), int(good.sum()), len(v), int(g[-1] - g[0])


def _shift(x, pad):
    return np.pad(x, ((0, 0), (pad, 0))) if pad > 0 else x


def align(tr: dict, sr=SR):
    """tr: {'full','band','drums'} float32 [2, n]. Returns (aligned tracks on one timeline with
    the sync click silenced and at the playthrough's own balance, report)."""
    notes = []
    clicks = {k: find_click(tr[k], sr) for k in ROLES}
    skip = int(0.5 * sr)
    lag = {"full": 0}
    how = {}
    for k in ("drums", "band"):
        c = None
        if clicks[k] is not None and clicks["full"] is not None:
            c = click_lag(tr[k], clicks[k], tr["full"], clicks["full"], sr)
        m, agree, tried, drift = music_lag(tr[k], tr["full"], skip, sr)
        sure = agree >= 3 and agree >= 0.5 * tried
        if c is not None and sure and abs(c - m) <= 0.012 * sr:
            lag[k], how[k] = c, "click and music agree"
        elif sure:
            lag[k], how[k] = m, "music"
            if c is not None:
                notes.append(f"The click and the music disagree by {abs(c - m) / sr * 1000:.0f} ms in the {LABEL[k]} file, so it was lined up by the music.")
        elif c is not None:
            lag[k], how[k] = c, "click"
            notes.append(f"The {LABEL[k]} file was lined up by its click only. Check it against the band.")
        else:
            raise RuntimeError(f"Couldn't line up the {LABEL[k]} file: no click at the start, and its sound "
                               "doesn't match the full mix. Are all three files from the same song?")
        if sure and abs(drift) > 0.005 * sr:
            notes.append(f"The {LABEL[k]} file drifts {abs(drift) / sr * 1000:.0f} ms against the full mix.")

    # lag = how much later the same moment is in the full mix. Pad every file up to the latest.
    low = min(lag.values())
    pads = {k: lag[k] - low for k in ROLES}
    out = {k: _shift(tr[k], pads[k]) for k in ROLES}
    n = max(x.shape[1] for x in out.values())
    out = {k: np.pad(x, ((0, 0), (0, n - x.shape[1]))) for k, x in out.items()}

    # silence the sync clicks: they are not music, and would be charted as a drum hit
    ends = [clicks[k] + pads[k] for k in ROLES if clicks[k] is not None]
    if ends:
        e, f = max(ends) + int(0.03 * sr), int(0.02 * sr)
        ramp = np.linspace(0, 1, f, dtype=np.float32)
        for k in ROLES:
            out[k] = out[k].copy()
            out[k][:, :e] = 0
            out[k][:, e:e + f] *= ramp[: out[k][:, e:e + f].shape[1]]

    # how loud drums and band are inside the full mix
    step = 7  # plenty of samples, and quick
    D, B, F = (out[k].mean(0)[::step].astype(np.float64) for k in ("drums", "band", "full"))
    A = np.stack([D, B], 1)
    g, *_ = np.linalg.lstsq(A, F, rcond=None)
    resid = 10 * np.log10(((F - A @ g) ** 2).sum() / ((F ** 2).sum() + 1e-12) + 1e-12)
    fits = resid < -6
    if fits and min(g) < -0.2:
        bad = "drums" if g[1] < g[0] else "band"
        raise RuntimeError(f"The file in the “{LABEL[bad]}” box looks like the full mix. Swap it with the one in the “{LABEL['full']}” box and add the song again.")
    if fits and min(g) > 0.05:
        out["drums"] = out["drums"] * np.float32(g[0])
        out["band"] = out["band"] * np.float32(g[1])
    elif not fits:
        notes.append("Drumless plus drums doesn't add up to the full mix, so the volumes were left as they are.")
    peak = float(np.abs(out["drums"] + out["band"]).max())
    if peak > 1.0:
        out["drums"], out["band"] = out["drums"] / peak, out["band"] / peak
    report = {
        "click": {k: (None if clicks[k] is None else round(clicks[k] / sr * 1000, 1)) for k in ROLES},
        "lag_ms": {k: round(lag[k] / sr * 1000, 2) for k in ("drums", "band")},
        "method": how,
        "mix_match_db": round(float(resid), 1),
        "notes": notes,
    }
    return out, report


# ---------------------------------------------------------------- hits from a clean drum track
_N = 2048


class _Spec:
    """Short spectra of the mid (L+R) and side (L-R) signal around a moment."""

    def __init__(self, drums, sr):
        self.sr = sr
        self.ch = ((drums[0] + drums[1]) / 2, (drums[0] - drums[1]) / 2)
        self.w = np.hanning(_N)
        self.f = np.fft.rfftfreq(_N, 1 / sr)
        ed = np.geomspace(35, 18000, 25)
        self.idx = []
        for a, b in zip(ed, ed[1:]):
            k = np.where((self.f >= a) & (self.f < b))[0]
            self.idx.append(k if len(k) else np.array([int(np.argmin(np.abs(self.f - np.sqrt(a * b))))]))

    def power(self, c, t):
        s = max(0, int(t * self.sr))
        x = self.ch[c][s:s + _N]
        if len(x) < _N:
            x = np.pad(x, (0, _N - len(x)))
        return np.abs(np.fft.rfft(x * self.w)) ** 2

    def rise(self, t):
        """What a hit at t adds to the sound: 24 bands of mid, 24 of side."""
        r = []
        for c, g in ((0, 1.0), (1, 1.5)):
            band = lambda tt: np.array([p[i].sum() for i in self.idx]) if (p := self.power(c, tt)) is not None else None
            post = np.maximum.reduce([band(t + o) for o in (-0.01, 0.0, 0.012)])
            r.append(np.sqrt(np.maximum(post - band(t - 0.065), 0)) * g)
        return np.concatenate(r) ** 0.6


def _peak_act(act, t):
    i = int(round(t * analysis.FPS))
    return act[max(0, i - 3):i + 4].max(0)


def rescue_quiet_hits(act, picks, th, spec):
    """Add kick / snare / tom hits that fell just under the AI's threshold when the drum's own
    sound, learnt from its clear hits in this song, really is there. Never removes a hit."""
    from scipy.optimize import nnls
    th = np.asarray(th)
    low = analysis.pick_peaks(act, list(th * 0.25))
    ev = []
    for t in sorted(t for c in low for t in c):
        if not ev or t - ev[-1] >= 0.035:
            ev.append(t)
    if len(ev) < 20:
        return picks, 0
    T = np.asarray(ev)
    P = np.array([_peak_act(act, t) for t in T])
    F = np.array([spec.rise(t) for t in T])
    tm, cls = [], []
    for c in range(5):
        others = np.delete(P < 0.25 * th, c, 1).all(1)
        solo = np.where((P[:, c] >= 1.5 * th[c]) & others)[0]
        X = F[solo]
        norm = np.linalg.norm(X, axis=1, keepdims=True) if len(X) else np.zeros((0, 1))
        X = X[norm[:, 0] > 0] / norm[norm[:, 0] > 0] if len(X) else X
        if len(X) < 3:
            continue
        k = min(3, len(X) // 6 + 1)
        C = X[np.linspace(0, len(X) - 1, k).astype(int)]
        for _ in range(20):
            lab = np.argmax(X @ C.T, 1)
            C = np.array([X[lab == j].mean(0) if (lab == j).any() else C[j] for j in range(k)])
            C /= np.linalg.norm(C, axis=1, keepdims=True)
        tm += list(C)
        cls += [c] * k
    if len(set(cls)) < 3:
        return picks, 0  # not enough clear hits to know what this kit sounds like
    W, cls = np.array(tm).T, np.array(cls)
    H = np.array([nnls(W, x)[0] for x in F])
    out, added = [np.asarray(p, float) for p in picks], 0
    for c in (0, 1, 2):
        if not (cls == c).any():
            continue
        E = H[:, cls == c].sum(1)
        clear = P[:, c] >= 2 * th[c]
        if clear.sum() < 5:
            continue
        ref = np.median(E[clear])
        quiet = P[:, c] < 0.1 * th[c]
        # hits of the other drums show how much of this sound turns up by accident
        floor = np.percentile(E[quiet], 95) if quiet.sum() >= 10 else 0.0
        need = max(0.25 * ref, 1.5 * floor)
        new = [t for t, a, e in zip(T, P[:, c], E) if 0.25 * th[c] <= a < th[c] and e >= need
               and (not len(out[c]) or np.abs(out[c] - t).min() > 0.05)]
        added += len(new)
        out[c] = np.sort(np.concatenate([out[c], new]))
    return out, added


def fill_runs(act, picks, th, beat):
    """A hi-hat or cymbal the AI was unsure about, sitting exactly between two sure ones of the
    same evenly spaced pattern, is a hit (usually masked by the snare)."""
    out = list(picks)
    for c in (3, 4):
        p = np.asarray(picks[c], float)
        add = []
        for a, b in zip(p, p[1:]):
            gap = b - a
            if not (0.2 < gap < 2.2 * beat):
                continue
            near = np.diff(p[(p > a - 4 * gap) & (p < b + 4 * gap)])
            if (np.abs(near - gap / 2) < 0.03).sum() < 3:
                continue  # the pattern around it isn't twice as fast
            if _peak_act(act, (a + b) / 2)[c] >= 0.3 * th[c]:
                add.append((a + b) / 2)
        out[c] = np.sort(np.concatenate([p, add]))
    return out


def refine_times(times, mono, sr=SR):
    """Move each hit from the AI's 10 ms frames to the actual attack in the audio."""
    hop = 64
    n = len(mono) // hop
    e = np.log10(1e-4 + np.abs(np.diff(mono, prepend=mono[:1]))[: n * hop].reshape(n, hop).max(1))
    k = 6  # about 9 ms
    rise = np.zeros(n)
    rise[k:] = e[k:] - np.minimum.reduce([e[k - i: n - i] for i in range(1, k + 1)])
    out = []
    for t in times:
        a, b = int((t - 0.025) * sr / hop), int((t + 0.02) * sr / hop)
        seg = rise[max(0, a):max(0, b)]
        if len(seg) and seg.max() > 0.35:
            j = max(0, a) + int(np.argmax(seg >= 0.85 * seg.max()))
            out.append(j * hop / sr)
        else:
            out.append(float(t))
    return np.asarray(out)


def tom_pitches(drums, times, snares=(), sr=SR):
    """Pitch of each tom, from what the hit adds to the sound, so a floor tom still ringing
    underneath doesn't count. Read from the stereo sides when the tom is panned: kick and snare
    sit in the middle and vanish there. Mono drum tracks fall back to the plain mix."""
    mid, side = (drums[0] + drums[1]) / 2, (drums[0] - drums[1]) / 2
    win = int(0.1 * sr)
    nfft = 1 << int(np.ceil(np.log2(win * 4)))
    f = np.fft.rfftfreq(nfft, 1 / sr)
    band = (f >= 55) & (f <= 450)
    w = np.hanning(win)

    def spec(x, s):
        s = max(0, s)
        seg = x[s:s + win]
        return np.abs(np.fft.rfft(np.pad(seg, (0, win - len(seg))) * w, nfft))[band] ** 2

    snares = np.asarray(snares, float)
    out, masked = [], []
    for t in times:
        a, b = int((t + 0.012) * sr), int((t - 0.012) * sr) - win
        em = np.sqrt((mid[a:a + win] ** 2).mean() + 1e-12) if a + win <= len(mid) else 1.0
        es = np.sqrt((side[a:a + win] ** 2).mean() + 1e-12) if a + win <= len(side) else 0.0
        x = side if es > 0.02 * em and es > 1e-3 else mid
        add = np.maximum(spec(x, a) - spec(x, b), 0)
        out.append(float(f[band][int(np.argmax(add if add.max() > 0 else spec(x, a)))]))
        masked.append(bool(len(snares) and np.abs(snares - t).min() < 0.04))
    out, masked = np.asarray(out), np.asarray(masked, bool)
    # under a snare hit the snare's own note hides the tom's: go by the toms played around it
    own = np.where(~masked)[0]
    if masked.any() and len(own) >= 4:
        times = np.asarray(times, float)
        for i in np.where(masked)[0]:
            near = own[np.argsort(np.abs(times[own] - times[i]))[:3]]
            out[i] = np.median(out[near])
    return out


def cymbal_lanes(times, strengths, beat, spec):
    """Ride (3) or crash (4). The usual rule reads the pattern: evenly spaced runs are a ride.
    With a clean track we can also hear it: when one run's top end dies away like this song's
    lone crashes, and another run's clearly doesn't, the first is a drummer riding the crash."""
    times = np.asarray(times, float)
    beat = min(beat, 0.65)  # in 6/8 the tracker may count dotted quarters, too long a step here
    lanes = analysis.cymbal_lanes(times, strengths, beat)
    n = len(times)
    if n < 10:
        return lanes, 0
    gap_next = np.append(np.diff(times), 9.0)
    gap_prev = np.insert(np.diff(times), 0, 9.0)
    lone = (gap_next > 1.4 * beat) & (gap_prev > 1.4 * beat)
    band = (spec.f >= 15000) & (spec.f < 18500)

    def decay(t):
        p0 = max(spec.power(0, t)[band].mean(), spec.power(0, t + 0.015)[band].mean())
        return 10 * np.log10((spec.power(0, t + 0.2)[band].mean() + 1e-9) / (p0 + 1e-9))

    ok = gap_next > 0.25
    if (lone & ok).sum() < 3:
        return lanes, 0
    D = np.array([decay(t) for t in times])
    crash = np.median(D[lone & ok])
    runs, i = [], 0
    while i < n:
        j = i
        while j + 1 < n and times[j + 1] - times[j] <= 1.05 * beat:
            j += 1
        r = np.arange(i, j + 1)
        if len(r) >= 4 and ok[r].sum() >= 4:
            runs.append((r, float(np.median(D[r[ok[r]]]))))
        i = j + 1
    if not any(m > crash + 8 for _, m in runs):
        return lanes, 0  # nothing sounds like a separate ride: keep the pattern rule
    changed = 0
    for r, m in runs:
        if m < crash + (6 if len(r) >= 6 else 12):  # a few hits in a row are rarely a ride part
            changed += int((lanes[r] == 3).sum())
            lanes[r] = 4
    return lanes, changed


def detect(act, beat, drums, sr=SR, sens=None):
    """Clean drum track -> raw notes [{t, lane, cym}] (not snapped) and a short report."""
    sens = {**analysis.DEFAULT_SENS, **(sens or {})}
    th = analysis.thresholds_from_sens(sens)
    picks = analysis.pick_peaks(act, th)
    spec = _Spec(drums, sr)
    picks, added = rescue_quiet_hits(act, picks, th, spec)
    picks = fill_runs(act, picks, th, beat)
    mono = drums.mean(0)
    picks = [refine_times(p, mono, sr) for p in picks]
    notes = []
    for lane, c in ((0, 0), (1, 1)):
        notes += [{"t": float(t), "lane": lane, "cym": False} for t in picks[c]]
    if len(picks[2]):
        for t, l in zip(picks[2], analysis.split_toms(tom_pitches(drums, picks[2], picks[1], sr))):
            notes.append({"t": float(t), "lane": int(l), "cym": False})
    notes += [{"t": float(t), "lane": 2, "cym": True} for t in picks[3]]
    crash_ride = 0
    if len(picks[4]):
        s = np.array([_peak_act(act, t)[4] for t in picks[4]])
        lanes, crash_ride = cymbal_lanes(picks[4], s, beat, spec)
        for t, l in zip(picks[4], lanes):
            notes.append({"t": float(t), "lane": int(l), "cym": True})
    return notes, {"quiet_hits_added": int(added), "ridden_crash_hits": int(crash_ride)}


# ---------------------------------------------------------------- snapping
def snap(notes, beats):
    """Snap to the beat map, treating the song as a whole: hits that keep landing on the same
    spot inside the beat (a swung off-beat, say) all go to the same grid line, the one closest to
    where the drummer really plays. What fits no such spot is snapped beat by beat as usual."""
    b = np.asarray(beats, float)
    if len(b) < 8 or len(notes) < 30:
        return analysis.snap_notes(notes, beats)
    ts = np.array([n["t"] for n in notes])
    bi = np.clip(np.searchsorted(b, ts, side="right") - 1, 0, len(b) - 2)
    per = b[bi + 1] - b[bi]
    fr = np.clip((ts - b[bi]) / per, 0, 0.9999)
    p = float(np.median(per))
    # how often each spot in the beat is hit (smoothed by about 10 ms)
    N = 480
    hist = np.bincount((fr * N).astype(int) % N, minlength=N).astype(float)
    x = np.minimum(np.arange(N), N - np.arange(N)) / N * p
    dens = np.fft.irfft(np.fft.rfft(hist) * np.fft.rfft(np.exp(-0.5 * (x / 0.010) ** 2)), N)
    dist = lambda u, v: np.abs((u - v + 0.5) % 1 - 0.5) * p  # seconds, around the beat
    spots = []
    for i in np.argsort(-dens):
        c = i / N
        if dens[i] < 3:
            break
        if all(dist(c, s) > 0.045 for s in spots) and (dist(fr, c) < 0.025).sum() >= 6:
            spots.append(c)
    if not spots:
        return analysis.snap_notes(notes, beats)
    grids = [(1, 0.0), (2, 0.0), (4, 0.0), (3, 0.004), (6, 0.006), (8, 0.008)] + ([(12, 0.010), (16, 0.012), (24, 0.014)] if p > 0.6 else [])
    target = []
    for s in spots:
        near = ((fr[dist(fr, s) < 0.03] - s + 0.5) % 1 - 0.5)
        c = s + float(np.median(near))
        cand = [(abs(c - round(c * d) / d) * p + pen, round(c * d) / d) for d, pen in grids]
        target.append(min(cand)[1])
    D = np.stack([dist(fr, s) for s in spots], 1)
    k = D.argmin(1)
    fixed, rest = [], []
    for i, n in enumerate(notes):
        if D[i, k[i]] > 0.045:
            rest.append(n)
            continue
        q = target[k[i]] + np.round(fr[i] - spots[k[i]])  # which side of the beat line
        j = int(bi[i] + np.floor(q))
        q -= np.floor(q)
        if not 0 <= j < len(b) - 1:
            rest.append(n)
            continue
        fixed.append({**n, "t": float(b[j] + q * (b[j + 1] - b[j]))})
    return analysis.dedupe(fixed + analysis.snap_notes(rest, beats))


# ---------------------------------------------------------------- beat map
def lock_to_hits(beats, segments, hits, max_move=0.04):
    """Steady stretches: fine-tune tempo and start so the grid sits on the drum attacks.
    The beat tracker works in 20 ms steps; the attacks are known to about 1 ms."""
    b = np.asarray(beats, float).copy()
    h = np.sort(np.asarray(hits, float))
    for t0, t1 in segments:
        i0, i1 = int(np.argmin(np.abs(b - t0))), int(np.argmin(np.abs(b - t1)))
        if i1 - i0 < 16:
            continue
        idx = np.arange(i0, i1 + 1)
        k, c = np.polyfit(idx, b[idx], 1)
        x = h[(h >= t0 - 0.05) & (h <= t1 + 0.05)]
        k0, c0 = k, c
        for tol in (0.035, 0.025, 0.018, 0.012, 0.012):
            if len(x) < 16:
                break
            pos = (x - c) / k
            best = None
            for div in (4, 6):
                q = np.round(pos * div) / div
                e = np.abs(pos - q) * k
                if best is None or e.mean() * div < best[0]:
                    best = (e.mean() * div, q, e)
            _, q, e = best
            use = e < tol
            if use.sum() < 16 or np.ptp(q[use]) < 8:
                break
            k, c = np.polyfit(q[use], x[use], 1)
        new = k * idx + c
        if np.abs(new - (k0 * idx + c0)).max() <= max_move:
            b[idx] = new
    # keep the order at the seams
    for i in range(1, len(b)):
        if b[i] <= b[i - 1] + 0.05:
            return [float(x) for x in beats]
    return [float(x) for x in b]


def bridge_steady(beats, measures, segments, raw_beats, raw_downbeats):
    """A song recorded to one click: when the steady stretches all sit on one even grid, use that
    grid between them too (and back to the start if the intro fits it), so a few bars where the
    tracker wobbled or counted three as two don't bend the beat or move the bar lines.
    Returns (beats, measures), unchanged if the song doesn't fit."""
    b = np.asarray(beats, float)
    if not segments:
        return beats, measures
    ends = [(int(np.argmin(np.abs(b - s))), int(np.argmin(np.abs(b - e)))) for s, e in segments]
    i0, i1 = max(ends, key=lambda x: x[1] - x[0])
    if i1 - i0 < 64:
        return beats, measures
    k, c = np.polyfit(np.arange(i0, i1 + 1), b[i0:i1 + 1], 1)
    off = lambda t, div=1: np.abs((np.asarray(t) - c) / k * div - np.round((np.asarray(t) - c) / k * div)) / div * k
    same = [(b[s], b[e]) for s, e in ends if np.median(off(b[s:e + 1])) < 0.03]
    t0, t1 = min(s for s, _ in same), max(e for _, e in same)
    raw = np.asarray(raw_beats, float)
    intro = raw[raw < t0]
    # soft intros are tracked a little late, so look for a constant offset rather than none
    turn = np.exp(2j * np.pi * 2 * (intro - c) / k).mean() if len(intro) else 1.0
    if len(intro) < 8 or (abs(turn) > 0.75 and abs(np.angle(turn)) / (4 * np.pi) * k < 0.06):
        t0 = 0.0
    n0, n1 = int(np.ceil((t0 - c) / k - 0.1)), int(round((t1 - c) / k))
    even = c + k * np.arange(n0, n1 + 1)
    even = even[even >= 0]
    before, after = b[b < even[0] - 0.5 * k], b[b > even[-1] + 0.5 * k]
    full = np.concatenate([before, even, after])

    # bar lines: one steady count through the even part, where the tracked downbeats mostly are
    old = b[[i for i in measures if i < len(b)]]
    meter = int(np.bincount(np.diff(measures)).argmax()) if len(measures) > 2 else 4
    lo, hi = len(before), len(before) + len(even)
    db = np.asarray(raw_downbeats, float)
    db = db[(db >= even[0] - 0.1) & (db <= even[-1] + 0.1)]
    pos = np.round((db - even[0]) / k).astype(int)[off(db) < 0.06]
    if len(pos) < 8:
        return beats, measures
    votes = np.bincount(pos % meter, minlength=meter)
    phase = int(votes.argmax())
    if votes[phase] < 0.6 * len(pos) or np.mean(pos[-8:] % meter == phase) < 0.5:
        return beats, measures  # the bars really do change: keep what was tracked
    ms = {int(np.argmin(np.abs(full - t))) for t in old if t < even[0] - 0.5 * k}
    ms |= set(range(lo + phase, hi, meter))
    ms |= {i for i in (int(np.argmin(np.abs(full - t))) for t in old if t > even[-1] + 0.5 * k) if i - max(ms) >= 2}
    if not before.size:
        ms.add(0)
    return [float(x) for x in full], sorted(ms)
