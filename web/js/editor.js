/* The chart editor: a flat, top-down drum highway you can play, edit with the mouse, and
   re-chart one part at a time by tapping along. Notes are kept in seconds; the beat map only
   decides the grid they snap to and how they are written into the .chart file. */
(function (G) {
  'use strict';
  const S = G.HDSprites;
  const PART_NAMES = ['Kick', 'Snare', 'Hi-hat / Tom 1', 'Ride / Tom 2', 'Crash / Floor tom', 'Beat'];
  const DPR = () => Math.min(2, G.devicePixelRatio || 1);

  class Editor {
    constructor(canvas, player, hooks) {
      this.cv = canvas; this.ctx = canvas.getContext('2d'); this.player = player; this.hooks = hooks || {};
      this.notes = []; this.beats = []; this.measures = []; this.wave = null;
      this.sel = new Set(); this.undoStack = []; this.redoStack = [];
      this.snapDiv = 4; this.zoom = 1; this.hover = null; this.drag = null; this.pass = null;
      this.beatEdit = false; this.selBeat = -1; this.hoverBeat = -1;
      this.opts = { showOld: true, snapTaps: true, preroll: true, tapOffsetMs: 0, metro: false, hitSounds: false, passFrom: 'here' };
      this.lastAdd = null; this.dirty = false;
      this._bind();
      const loop = () => { this.player.tick(); this.draw(); requestAnimationFrame(loop); };
      requestAnimationFrame(loop);
    }

    /* ------------------------------------------------------------ data */
    load(proj, wave) {
      this.proj = proj;
      this.notes = (proj.notes || []).map((n) => ({ t: +n.t, lane: n.lane | 0, cym: !!n.cym }));
      this.sortNotes();
      this.beats = (proj.beats || []).slice();
      this.measures = (proj.measures || []).slice();
      this.wave = wave; this.sel.clear(); this.undoStack = []; this.redoStack = []; this.pass = null; this.selBeat = -1;
      this.refreshClicks();
    }
    sortNotes() { this.notes.sort((a, b) => a.t - b.t || a.lane - b.lane); }
    snapshot() { return { notes: this.notes.map((n) => ({ ...n })), beats: this.beats.slice(), measures: this.measures.slice() }; }
    restore(s) { this.notes = s.notes.map((n) => ({ ...n })); this.beats = s.beats.slice(); this.measures = s.measures.slice(); this.sel.clear(); this.changed(); }
    pushUndo(snap) { this.undoStack.push(snap || this.snapshot()); if (this.undoStack.length > 300) this.undoStack.shift(); this.redoStack = []; }
    undo() { if (!this.undoStack.length) return this.toast('Nothing to undo'); this.redoStack.push(this.snapshot()); this.restore(this.undoStack.pop()); }
    redo() { if (!this.redoStack.length) return this.toast('Nothing to redo'); this.undoStack.push(this.snapshot()); this.restore(this.redoStack.pop()); }
    changed() { this.sortNotes(); this.dirty = true; this.refreshClicks(); this.hooks.onChange && this.hooks.onChange(); }
    toast(s) { this.hooks.toast && this.hooks.toast(s); }
    exportData() { return { notes: this.notes.map((n) => ({ t: +n.t.toFixed(5), lane: n.lane, cym: n.cym })), beats: this.beats, measures: this.measures }; }

    /* one note per lane per moment */
    dedupe() {
      this.sortNotes(); const out = []; const seen = new Map();
      for (const n of this.notes) {
        const k = n.lane + ':' + Math.round(n.t * 1000);
        if (seen.has(k)) { if (this.sel.has(n)) { out[seen.get(k)] = n; } continue; }
        seen.set(k, out.length); out.push(n);
      }
      this.notes = out;
    }

    /* ------------------------------------------------------------ beat map helpers */
    beatIndex(t) { // index k with beats[k] <= t
      const b = this.beats; let lo = 0, hi = b.length - 1;
      if (!b.length || t < b[0]) return -1;
      while (lo < hi) { const m = (lo + hi + 1) >> 1; if (b[m] <= t) lo = m; else hi = m - 1; }
      return lo;
    }
    period(k) { const b = this.beats; if (b.length < 2) return 0.5; k = Math.max(0, Math.min(k, b.length - 2)); return b[k + 1] - b[k]; }
    beatTime(k) { // with extrapolation
      const b = this.beats; if (!b.length) return k * 0.5;
      if (k < 0) return b[0] + k * this.period(0);
      if (k >= b.length) return b[b.length - 1] + (k - b.length + 1) * this.period(b.length - 2);
      return b[k];
    }
    fracBeat(t) {
      const b = this.beats; if (b.length < 2) return t / 0.5;
      let k = this.beatIndex(t);
      if (k < 0) return (t - b[0]) / this.period(0);
      if (k >= b.length - 1) return b.length - 1 + (t - b[b.length - 1]) / this.period(b.length - 2);
      return k + (t - b[k]) / (b[k + 1] - b[k]);
    }
    timeOfFrac(f) { const k = Math.floor(f); const t0 = this.beatTime(k), t1 = this.beatTime(k + 1); return t0 + (f - k) * (t1 - t0); }
    snap(t, div) {
      div = div === undefined ? this.snapDiv : div; if (!div) return t;
      const f = this.fracBeat(t); return this.timeOfFrac(Math.round(f * div) / div);
    }
    stepTime(t, dir, bars) {
      if (bars) {
        const k = Math.round(this.fracBeat(t)); const m = this.measureOf(k);
        const target = dir > 0 ? this.measures[m.index + 1] : (k > this.measures[m.index] ? this.measures[m.index] : this.measures[Math.max(0, m.index - 1)]);
        return this.beatTime(target === undefined ? k + dir * 4 : target);
      }
      const div = this.snapDiv || 4; const f = this.fracBeat(t);
      const q = Math.round(f * div); const cur = Math.abs(f * div - q) < 0.02 ? q : (dir > 0 ? Math.floor(f * div) : Math.ceil(f * div));
      return this.timeOfFrac((cur + dir) / div);
    }
    measureOf(k) { // {index, bar(1-based), beatInBar(1-based)}
      const ms = this.measures; let lo = 0, hi = ms.length - 1;
      if (!ms.length || k < ms[0]) return { index: 0, bar: 1, beat: k + 1 };
      while (lo < hi) { const m = (lo + hi + 1) >> 1; if (ms[m] <= k) lo = m; else hi = m - 1; }
      return { index: lo, bar: lo + 1, beat: k - ms[lo] + 1 };
    }
    barLabel(t) {
      const f = this.fracBeat(t); const k = Math.floor(f + 1e-6); const m = this.measureOf(k);
      const sub = f - k; let s = '';
      if (sub > 0.02) { const q = Math.round(sub * 4); s = ['', 'e', '&', 'a', ''][q] || ''; }
      return `Bar ${m.bar} · ${m.beat}${s}`;
    }
    isMeasureStart(k) { return this._mset ? this._mset.has(k) : false; }

    /* ------------------------------------------------------------ clicks */
    refreshClicks() {
      this._mset = new Set(this.measures);
      const list = [];
      if (this.opts.metro) for (let k = 0; k < this.beats.length; k++) list.push({ t: this.beats[k], hi: this._mset.has(k), vol: 0.35 });
      if (this.opts.hitSounds) { let last = -1; for (const n of this.notes) { if (Math.abs(n.t - last) > 0.003) list.push({ t: n.t, hi: true, vol: 0.25 }); last = n.t; } }
      list.sort((a, b) => a.t - b.t); this.player.setClicks(list);
    }

    /* ------------------------------------------------------------ geometry */
    geom() {
      const dpr = DPR(); const W = this.cv.clientWidth, H = this.cv.clientHeight;
      if (this.cv.width !== Math.round(W * dpr) || this.cv.height !== Math.round(H * dpr)) { this.cv.width = Math.round(W * dpr); this.cv.height = Math.round(H * dpr); }
      const laneW = Math.max(56, Math.min(118, (W - 190) / 5.2));
      const kickW = laneW * 0.78, wfW = Math.min(110, laneW * 1.05), gap = 10;
      const total = wfW + gap + kickW + 4 * laneW;
      const x0 = Math.max(8, (W - total) / 2 + 24);
      const g = { W, H, dpr, laneW, kickW, wfW, wfX: x0, kickX: x0 + wfW + gap, strikeY: H * 0.84, pps: 340 * this.zoom };
      g.lanesX = g.kickX + kickW; g.right = g.lanesX + 4 * laneW;
      g.gemW = laneW * 0.84; g.gemH = Math.max(14, Math.min(g.gemW * 0.4, 0.07 * g.pps + 8));
      return g;
    }
    laneLeft(g, lane) { return lane === 0 ? g.kickX : g.lanesX + (lane - 1) * g.laneW; }
    laneW_(g, lane) { return lane === 0 ? g.kickW : g.laneW; }
    laneAtX(g, x) { if (x >= g.kickX && x < g.lanesX) return 0; if (x >= g.lanesX && x < g.right) return 1 + Math.floor((x - g.lanesX) / g.laneW); return -1; }
    yAt(g, t, now) { return g.strikeY - (t - now) * g.pps; }
    tAt(g, y, now) { return now + (g.strikeY - y) / g.pps; }
    visibleNotes(t0, t1) {
      const a = this.notes; let lo = 0, hi = a.length;
      while (lo < hi) { const m = (lo + hi) >> 1; if (a[m].t < t0) lo = m + 1; else hi = m; }
      const out = []; for (let i = lo; i < a.length && a[i].t <= t1; i++) out.push(a[i]); return out;
    }
    noteAt(g, x, y, now) {
      const lane = this.laneAtX(g, x); if (lane < 0) return null;
      const t = this.tAt(g, y, now); const tol = (g.gemH / 2 + 4) / g.pps;
      let best = null, bd = 1e9;
      for (const n of this.visibleNotes(t - tol, t + tol)) {
        if (n.lane !== lane || this.hiddenByPass(n, now)) continue;
        const d = Math.abs(n.t - t); if (d < bd) { bd = d; best = n; }
      }
      return best;
    }
    beatLineAt(g, y, now) {
      const t = this.tAt(g, y, now); const tol = 6 / g.pps; const k = this.beatIndex(t + tol);
      for (const j of [k, k + 1, k - 1]) if (j >= 0 && j < this.beats.length && Math.abs(this.beats[j] - t) <= tol) return j;
      return -1;
    }
    hiddenByPass(n, now) {
      const p = this.pass; if (!p || p.part === 5 || n._tap) return false;
      return n.lane === p.part && n.t >= p.t0 - 0.0005 && (n.t <= now || !this.opts.showOld);
    }

    /* ------------------------------------------------------------ drawing */
    draw() {
      if (!this.proj) return;
      const g = this.geom(), c = this.ctx, now = this.player.time;
      c.setTransform(g.dpr, 0, 0, g.dpr, 0, 0);
      c.clearRect(0, 0, g.W, g.H);
      const tTop = this.tAt(g, 0, now) + 0.3, tBot = this.tAt(g, g.H, now) - 0.3;

      // lanes
      c.fillStyle = 'rgba(14,12,30,0.92)'; c.fillRect(g.kickX, 0, g.right - g.kickX, g.H);
      for (let l = 0; l < 5; l++) {
        const x = this.laneLeft(g, l), w = this.laneW_(g, l);
        const lg = c.createLinearGradient(0, 0, 0, g.H); lg.addColorStop(0, S.rgba(S.LANE_COLOR[l], 0.0)); lg.addColorStop(1, S.rgba(S.LANE_COLOR[l], 0.09));
        c.fillStyle = lg; c.fillRect(x, 0, w, g.H);
      }
      c.strokeStyle = 'rgba(255,255,255,0.10)'; c.lineWidth = 1;
      for (let l = 1; l <= 4; l++) { const x = this.laneLeft(g, l) + 0.5; c.beginPath(); c.moveTo(x, 0); c.lineTo(x, g.H); c.stroke(); }
      c.strokeStyle = 'rgba(255,140,0,0.35)'; c.beginPath(); c.moveTo(g.lanesX + 0.5, 0); c.lineTo(g.lanesX + 0.5, g.H); c.stroke();

      // waveform of the drum stem
      if (this.wave && this.wave.drums) {
        const w = this.wave, ps = w.per_sec, d = w.drums, s = w.song, cx = g.wfX + g.wfW / 2;
        c.fillStyle = 'rgba(255,255,255,0.03)'; c.fillRect(g.wfX, 0, g.wfW, g.H);
        for (let y = 0; y < g.H; y += 2) {
          const t = this.tAt(g, y, now), i = Math.floor(t * ps); if (i < 0 || i >= d.length) continue;
          const t2 = this.tAt(g, y + 2, now), i2 = Math.max(0, Math.floor(t2 * ps));
          let v = 0, vs = 0; for (let j = Math.min(i, i2); j <= Math.max(i, i2); j++) { v = Math.max(v, d[j] || 0); if (s) vs = Math.max(vs, s[j] || 0); }
          if (s) { c.fillStyle = 'rgba(162,156,194,0.18)'; const ws = vs / 255 * g.wfW / 2; c.fillRect(cx - ws, y, ws * 2, 2); }
          c.fillStyle = 'rgba(127,227,255,0.75)'; const wv = v / 255 * g.wfW / 2; c.fillRect(cx - wv, y, wv * 2, 2);
        }
      }

      // beat grid
      const kA = Math.max(0, this.beatIndex(tBot)), kB = Math.min(this.beats.length - 1, this.beatIndex(tTop) + 1);
      c.font = '600 12px Inter, sans-serif'; c.textAlign = 'right'; c.textBaseline = 'middle';
      for (let k = Math.max(0, kA - 1); k <= kB && k < this.beats.length; k++) {
        const y = this.yAt(g, this.beats[k], now);
        const ms = this._mset.has(k);
        if (this.snapDiv > 1 && k + 1 < this.beats.length) {
          const y2 = this.yAt(g, this.beats[k + 1], now);
          c.strokeStyle = 'rgba(255,255,255,0.05)';
          for (let s2 = 1; s2 < this.snapDiv; s2++) { const yy = y + (y2 - y) * s2 / this.snapDiv; c.beginPath(); c.moveTo(g.kickX, yy); c.lineTo(g.right, yy); c.stroke(); }
        }
        let col = ms ? 'rgba(255,255,255,0.55)' : 'rgba(255,255,255,0.2)', lw = ms ? 2 : 1;
        if (this.beatEdit) { col = ms ? 'rgba(127,227,255,0.95)' : 'rgba(127,227,255,0.5)'; lw = ms ? 3 : 2; }
        if (k === this.selBeat) { col = '#ff8c00'; lw = 3; } else if (this.beatEdit && k === this.hoverBeat) { col = '#ffffff'; lw = 3; }
        c.strokeStyle = col; c.lineWidth = lw; c.beginPath(); c.moveTo(g.kickX, y); c.lineTo(g.right, y); c.stroke();
        if (ms) { c.fillStyle = 'rgba(255,255,255,0.75)'; c.fillText(String(this.measureOf(k).bar), g.wfX - 8, y); }
        if (this.beatEdit && k + 1 < this.beats.length && (ms || g.pps * this.period(k) > 60)) {
          c.fillStyle = 'rgba(127,227,255,0.8)'; c.textAlign = 'left';
          c.fillText((60 / (this.beats[k + 1] - this.beats[k])).toFixed(1), g.right + 8, y - 8); c.textAlign = 'right';
        }
      }
      c.lineWidth = 1;

      // pass region
      if (this.pass) {
        const p = this.pass, y0 = this.yAt(g, p.t0, now);
        const x = p.part === 5 ? g.kickX : this.laneLeft(g, p.part), w = p.part === 5 ? g.right - g.kickX : this.laneW_(g, p.part);
        c.fillStyle = 'rgba(255,255,255,0.07)'; c.fillRect(x, Math.min(y0, g.strikeY), w, Math.abs(g.strikeY - y0));
        c.strokeStyle = '#fff'; c.lineWidth = 2; c.setLineDash([6, 6]); c.beginPath(); c.moveTo(x, y0); c.lineTo(x + w, y0); c.stroke(); c.setLineDash([]); c.lineWidth = 1;
      }

      // strike line + pads
      const sy = g.strikeY;
      c.drawImage(S.sprite('padk', () => S.padSprite(S.COLORS.kick)), g.kickX + 2, sy - g.gemH * 0.55, g.kickW - 4, g.gemH * 1.1);
      for (let l = 1; l <= 4; l++) {
        const x = this.laneLeft(g, l) + (g.laneW - g.gemW) / 2;
        c.drawImage(S.sprite('pad' + l, () => S.padSprite(S.LANE_COLOR[l])), x - 2, sy - g.gemH * 0.55, g.gemW + 4, g.gemH * 1.1);
      }

      // notes: kicks first (bar across the lanes), then pads
      const vis = this.visibleNotes(tBot, tTop);
      for (const n of vis) if (n.lane === 0) this.drawNote(g, n, now);
      for (const n of vis) if (n.lane !== 0) this.drawNote(g, n, now);

      // ghost for click-to-add
      if (this.hover && !this.drag && !this.player.playing && this.hover.lane >= 0 && !this.hover.note && !this.beatEdit) {
        const t = this.snap(this.hover.t); c.globalAlpha = 0.35; this.drawGem(g, this.hover.lane, false, this.yAt(g, t, now), false); c.globalAlpha = 1;
      }
      // box select
      if (this.drag && this.drag.kind === 'box' && this.drag.moved) {
        const d = this.drag; const y0 = this.yAt(g, d.t0, now);
        c.strokeStyle = 'rgba(127,227,255,0.9)'; c.fillStyle = 'rgba(127,227,255,0.12)';
        c.fillRect(Math.min(d.x0, d.x1), Math.min(y0, d.y1), Math.abs(d.x1 - d.x0), Math.abs(d.y1 - y0));
        c.strokeRect(Math.min(d.x0, d.x1) + 0.5, Math.min(y0, d.y1) + 0.5, Math.abs(d.x1 - d.x0), Math.abs(d.y1 - y0));
      }
      // labels under the strike line
      c.textAlign = 'center'; c.textBaseline = 'top'; c.font = '800 12px Oxanium, Inter, sans-serif';
      for (let l = 0; l <= 4; l++) {
        c.fillStyle = S.LANE_COLOR[l]; const cx = this.laneLeft(g, l) + this.laneW_(g, l) / 2;
        S.LANE_LABEL[l].split('\n').forEach((ln, i) => c.fillText(ln, cx, sy + g.gemH * 0.75 + i * 14));
      }
      c.fillStyle = 'rgba(162,156,194,0.8)'; c.font = '600 11px Inter, sans-serif'; c.fillText('DRUM STEM', g.wfX + g.wfW / 2, sy + g.gemH * 0.75);
      // fade at the top
      const fg = c.createLinearGradient(0, 0, 0, 60); fg.addColorStop(0, 'rgba(6,5,12,1)'); fg.addColorStop(1, 'rgba(6,5,12,0)');
      c.fillStyle = fg; c.fillRect(0, 0, g.W, 60);
      this.hooks.onFrame && this.hooks.onFrame(now);
    }
    drawGem(g, lane, cym, y, selected, alpha) {
      const c = this.ctx;
      if (lane === 0) {
        const h = Math.max(8, g.gemH * 0.42);
        c.globalAlpha = (alpha || 1) * 0.55;
        c.drawImage(S.sprite('kick', () => S.kickSprite(S.COLORS.kick)), g.lanesX + 2, y - h / 2, 4 * g.laneW - 4, h);
        c.globalAlpha = alpha || 1;
        c.drawImage(S.sprite('kick', () => S.kickSprite(S.COLORS.kick)), g.kickX + 4, y - h * 0.65, g.kickW - 8, h * 1.3);
        if (selected) { c.strokeStyle = '#fff'; c.lineWidth = 2.5; c.strokeRect(g.kickX + 2, y - h * 0.75 - 2, g.kickW - 4, h * 1.5 + 4); c.lineWidth = 1; }
        c.globalAlpha = 1; return;
      }
      const col = S.LANE_COLOR[lane], isC = cym && lane >= 2;
      const spr = S.sprite((isC ? 'c' : 't') + lane, () => (isC ? S.cymbalSprite(col, false) : S.tomSprite(col, false)));
      const w = isC ? g.gemW * 1.02 : g.gemW, h = g.gemH * (isC ? 1.08 : 1);
      const x = this.laneLeft(g, lane) + (g.laneW - w) / 2;
      c.globalAlpha = alpha || 1;
      c.drawImage(spr, x, y - h / 2, w, h);
      if (selected) {
        c.shadowColor = '#fff'; c.shadowBlur = 12; c.strokeStyle = '#fff'; c.lineWidth = 3;
        S.rr(c, x - 3, y - h / 2 - 3, w + 6, h + 6, 8); c.stroke(); c.shadowBlur = 0; c.lineWidth = 1;
      }
      c.globalAlpha = 1;
    }
    drawNote(g, n, now) {
      let alpha = 1;
      if (this.pass && this.pass.part !== 5 && !n._tap && n.lane === this.pass.part && n.t >= this.pass.t0 - 0.0005) {
        if (n.t <= now || !this.opts.showOld) return; alpha = 0.3;
      }
      const y = this.yAt(g, n.t, now);
      if (n.t < now - 0.001 && this.player.playing) alpha *= 0.55;
      this.drawGem(g, n.lane, n.cym, y, this.sel.has(n), alpha);
    }

    /* ------------------------------------------------------------ editing ops */
    addNote(t, lane, cym) {
      const ex = this.notes.find((n) => n.lane === lane && Math.abs(n.t - t) < 0.002);
      if (ex) return ex;
      const n = { t, lane, cym: !!cym && lane >= 2 }; this.notes.push(n); return n;
    }
    deleteNotes(list) { const s = new Set(list); this.notes = this.notes.filter((n) => !s.has(n)); for (const n of list) this.sel.delete(n); }
    deleteSelected() { if (!this.sel.size) return; this.pushUndo(); this.deleteNotes([...this.sel]); this.changed(); }
    toggleCymbalSelected() {
      const list = [...this.sel].filter((n) => n.lane >= 2); if (!list.length) return this.toast('Pick yellow, blue or green notes first');
      this.pushUndo(); const to = !list.every((n) => n.cym); for (const n of list) n.cym = to; this.changed();
    }
    selectAll() { this.sel = new Set(this.notes); this.hooks.onSel && this.hooks.onSel(); }
    resnap(list) {
      list = list || [...this.sel]; if (!list.length) return this.toast('Select notes first (drag a box), or use "Snap all notes"');
      this.pushUndo(); const div = this.snapDiv || 4; for (const n of list) n.t = this.snap(n.t, div); this.dedupe(); this.changed();
      this.toast(`Snapped ${list.length} notes`);
    }

    /* ------------------------------------------------------------ beat map ops */
    _remapMeasures(oldBeats, newBeats, keepFrom, keepTo) {
      const times = this.measures.map((i) => oldBeats[i]).filter((t) => t !== undefined && (keepFrom === undefined || t < keepFrom || t > keepTo));
      const out = new Set();
      for (const t of times) {
        let lo = 0, hi = newBeats.length - 1;
        while (lo < hi) { const m = (lo + hi) >> 1; if (newBeats[m] < t) lo = m + 1; else hi = m; }
        let k = lo; if (k > 0 && Math.abs(newBeats[k - 1] - t) < Math.abs(newBeats[k] - t)) k--;
        out.add(k);
      }
      return out;
    }
    moveBeat(k, t, shiftAll, base) {
      const b = this.beats;
      if (shiftAll) {
        const d = t - base[k]; const minT = k > 0 ? b[k - 1] + 0.06 : 0;
        const dd = Math.max(d, minT - base[k]);
        for (let i = k; i < b.length; i++) b[i] = base[i] + dd;
      } else {
        const lo = k > 0 ? b[k - 1] + 0.06 : 0, hi = k + 1 < b.length ? b[k + 1] - 0.06 : 1e9;
        b[k] = Math.max(lo, Math.min(hi, t));
      }
    }
    insertBeat(t) {
      const k = this.beatIndex(t) + 1; if (k <= 0) return;
      if (t - this.beats[k - 1] < 0.06 || (k < this.beats.length && this.beats[k] - t < 0.06)) return this.toast('Too close to another beat');
      this.pushUndo(); this.beats.splice(k, 0, t);
      this.measures = this.measures.map((m) => (m >= k ? m + 1 : m)); this.selBeat = k; this.changed();
    }
    deleteBeat(k) {
      if (this.beats.length < 3) return; this.pushUndo(); this.beats.splice(k, 1);
      this.measures = [...new Set(this.measures.map((m) => (m > k ? m - 1 : m)))].sort((a, b) => a - b); this.selBeat = -1; this.changed();
    }
    barStartsAt(k, bpb) {
      if (k < 0) return this.toast('Click a beat line first (with "Edit beat lines" on)');
      this.pushUndo(); const keep = this.measures.filter((m) => m < k);
      for (let i = k; i < this.beats.length; i += bpb) keep.push(i);
      // the beats just before k: whole bars back from k
      this.measures = [...new Set(keep)].sort((a, b) => a - b); this.changed();
      this.toast(`Bars of ${bpb} from bar ${this.measureOf(k).bar}`);
    }
    shiftAllBeats(d) { this.pushUndo(); this.beats = this.beats.map((t) => Math.max(0, t + d)); this.changed(); }

    /* ------------------------------------------------------------ tap passes */
    startPass(part) {
      if (this.pass) this.finishPass(false);
      if (!this.beats.length && part !== 5) return;
      this.player.pause();
      const t0 = this.opts.passFrom === 'start' ? 0 : this.player.time;
      let from = t0;
      if (this.opts.preroll) { const k = Math.max(0, this.beatIndex(t0)); const m = this.measureOf(k); const prev = this.measures[Math.max(0, m.index - (this.beats[this.measures[m.index]] >= t0 - 0.01 ? 1 : 0))]; from = Math.min(t0, this.beatTime(prev === undefined ? k - 4 : prev)); if (t0 - from < 0.5) from = this.beatTime(Math.max(0, Math.round(this.fracBeat(t0)) - 4)); }
      this.pass = { part, t0, taps: [], snap: this.snapshot() };
      this.sel.clear();
      this.player.seek(Math.max(0, Math.min(from, t0)));
      this.player.play();
      this.hooks.onPass && this.hooks.onPass(this.pass);
    }
    tap(e, key) {
      const p = this.pass; if (!p) return;
      let t = this.player.timeAt(e.timeStamp) - (this.opts.tapOffsetMs / 1000) * this.player.rate;
      if (t < p.t0 - 0.06) return;
      if (p.part === 5) { // beat taps, not snapped
        if (p.taps.length && t - p.taps[p.taps.length - 1].t < 0.12) return;
        p.taps.push({ t }); return;
      }
      t = Math.max(p.t0, t);
      if (this.opts.snapTaps && this.snapDiv) t = this.snap(t);
      const cym = p.part >= 2 && key !== 'j';
      const ex = this.notes.find((n) => n._tap && n.lane === p.part && Math.abs(n.t - t) < 0.002);
      if (ex) { ex.cym = cym; return; }
      const n = { t, lane: p.part, cym, _tap: true }; this.notes.push(n); this.sortNotes(); p.taps.push(n);
    }
    finishPass(keep) {
      const p = this.pass; if (!p) return;
      const tEnd = this.player.time; this.player.pause(); this.pass = null;
      if (!keep) { this.restore(p.snap); this.toast('Pass cancelled, nothing changed'); this.hooks.onPass && this.hooks.onPass(null); return; }
      if (p.part === 5) {
        const taps = p.taps.map((x) => x.t).filter((t) => t >= p.t0 - 0.06);
        if (taps.length < 2) { this.restore(p.snap); this.toast('Need at least two beat taps'); this.hooks.onPass && this.hooks.onPass(null); return; }
        const old = this.beats.slice(); const a = taps[0], z = taps[taps.length - 1];
        const keepB = old.filter((t) => t < a - 0.6 * this.period(Math.max(0, this.beatIndex(a))) || t > z + 0.6 * this.period(Math.max(0, this.beatIndex(z))));
        const nb = [...keepB, ...taps].sort((x, y) => x - y).filter((t, i, arr) => i === 0 || t - arr[i - 1] > 0.08);
        const ms = this._remapMeasures(old, nb, a - 0.05, z + 0.05);
        const bpb = (this.hooks.getBpb && this.hooks.getBpb()) || 4;
        const first = nb.indexOf(taps.find((t) => nb.includes(t)));
        for (let i = first; i < nb.length && nb[i] <= z + 0.01; i += bpb) ms.add(i);
        this.undoStack.push(p.snap); this.redoStack = [];
        this.beats = nb; this.measures = [...ms].sort((x, y) => x - y);
        this.changed(); this.toast(`Beat map replaced from ${fmt(a)} to ${fmt(z)} (${taps.length} beats)`);
        this.hooks.onPass && this.hooks.onPass(null); return;
      }
      // replace the part between t0 and where we stopped
      const taps = new Set(p.taps);
      this.notes = this.notes.filter((n) => taps.has(n) || !(n.lane === p.part && n.t >= p.t0 - 0.0005 && n.t <= tEnd + 0.0005));
      for (const n of this.notes) delete n._tap;
      this.undoStack.push(p.snap); this.redoStack = [];
      this.dedupe(); this.changed();
      this.toast(`${PART_NAMES[p.part]}: ${p.taps.length} taps kept from ${fmt(p.t0)} to ${fmt(tEnd)}`);
      this.hooks.onPass && this.hooks.onPass(null);
    }

    /* ------------------------------------------------------------ input */
    _bind() {
      const cv = this.cv;
      const pos = (e) => { const r = cv.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
      cv.addEventListener('contextmenu', (e) => e.preventDefault());
      cv.addEventListener('mousedown', (e) => {
        if (!this.proj || this.pass) return;
        const g = this.geom(), { x, y } = pos(e), now = this.player.time;
        if (e.button === 2) {
          if (this.beatEdit) { const k = this.beatLineAt(g, y, now); if (k >= 0) { this.deleteBeat(k); return; } }
          this.drag = { kind: 'erase', snap: this.snapshot(), erased: 0 };
          this._erase(g, x, y, now); return;
        }
        if (e.button !== 0) return;
        if (this.beatEdit) {
          const k = this.beatLineAt(g, y, now);
          if (k >= 0) { this.selBeat = k; this.drag = { kind: 'beat', k, shift: e.shiftKey, base: this.beats.slice(), y0: y, snap: this.snapshot(), moved: false }; this.hooks.onSel && this.hooks.onSel(); return; }
        }
        const n = this.noteAt(g, x, y, now);
        if (n) {
          if (e.shiftKey || e.ctrlKey) { if (this.sel.has(n)) { this.sel.delete(n); this.hooks.onSel && this.hooks.onSel(); return; } this.sel.add(n); }
          else if (!this.sel.has(n)) { this.sel = new Set([n]); }
          this.drag = { kind: 'move', anchor: n, x0: x, y0: y, orig: new Map([...this.sel].map((m) => [m, { t: m.t, lane: m.lane }])), snap: this.snapshot(), moved: false };
          this.hooks.onSel && this.hooks.onSel(); return;
        }
        const lane = this.laneAtX(g, x);
        if (lane >= 0) { this.drag = { kind: 'box', x0: x, y0: y, x1: x, y1: y, t0: this.tAt(g, y, now), lane, moved: false, add: e.shiftKey || e.ctrlKey }; return; }
        this.drag = { kind: 'pan', y0: y, t0: now };
      });
      G.addEventListener('mousemove', (e) => {
        if (!this.proj) return;
        const g = this.geom(), { x, y } = pos(e), now = this.player.time;
        const inside = x >= 0 && y >= 0 && x <= g.W && y <= g.H;
        this.hover = inside ? { lane: this.laneAtX(g, x), t: this.tAt(g, y, now), note: this.noteAt(g, x, y, now) } : null;
        this.hoverBeat = this.beatEdit && inside ? this.beatLineAt(g, y, now) : -1;
        cv.style.cursor = this.beatEdit && this.hoverBeat >= 0 ? 'ns-resize' : (this.hover && this.hover.note ? 'grab' : 'crosshair');
        const d = this.drag; if (!d) return;
        if (d.kind === 'erase') { this._erase(g, x, y, now); return; }
        if (d.kind === 'pan') { if (!this.player.playing) this.player.seek(d.t0 + (y - d.y0) / g.pps); return; }
        if (d.kind === 'beat') { d.moved = d.moved || Math.abs(y - d.y0) > 2; if (d.moved) this.moveBeat(d.k, this.tAt(g, y, now), d.shift, d.base); return; }
        if (d.kind === 'box') { d.x1 = x; d.y1 = y; if (Math.abs(x - d.x0) + Math.abs(y - d.y0) > 5) d.moved = true; return; }
        if (d.kind === 'move') {
          if (!d.moved && Math.abs(x - d.x0) + Math.abs(y - d.y0) < 4) return;
          d.moved = true;
          const a0 = d.orig.get(d.anchor); const dt = (d.y0 - y) / g.pps;
          const newA = this.snap(a0.t + dt); const delta = newA - a0.t;
          const dl = Math.round((x - d.x0) / g.laneW);
          for (const [n, o] of d.orig) {
            n.t = this.snapDiv ? this.snap(o.t + delta) : o.t + delta;
            if (o.lane !== 0) n.lane = Math.max(1, Math.min(4, o.lane + dl));
            if (n.lane === 1) n.cym = false;
          }
          this.sortNotes();
        }
      });
      G.addEventListener('mouseup', (e) => {
        const d = this.drag; if (!d) return; this.drag = null;
        const g = this.geom(), { x, y } = pos(e), now = this.player.time;
        if (d.kind === 'erase') { if (d.erased) { this.pushUndo(d.snap); this.changed(); } return; }
        if (d.kind === 'beat') { if (d.moved) { this.pushUndo(d.snap); this.changed(); } return; }
        if (d.kind === 'move') { if (d.moved) { this.pushUndo(d.snap); this.dedupe(); this.changed(); } return; }
        if (d.kind === 'box') {
          if (d.moved) {
            const t1 = this.tAt(g, y, now); const lo = Math.min(d.t0, t1), hi = Math.max(d.t0, t1);
            const l1 = this.laneAtX(g, Math.min(d.x0, x)), l2 = this.laneAtX(g, Math.max(d.x0, x));
            const la = l1 < 0 ? 0 : l1, lb = l2 < 0 ? 4 : l2;
            if (!d.add) this.sel.clear();
            for (const n of this.visibleNotes(lo, hi)) if (n.lane >= la && n.lane <= lb) this.sel.add(n);
            this.hooks.onSel && this.hooks.onSel(); return;
          }
          // a plain click on an empty lane adds a note
          if (this.sel.size) { this.sel.clear(); this.hooks.onSel && this.hooks.onSel(); }
          const t = this.snap(d.t0); this.pushUndo();
          const n = this.addNote(t, d.lane, false); this.lastAdd = { n, at: performance.now() };
          this.changed(); return;
        }
      });
      cv.addEventListener('dblclick', (e) => {
        if (!this.proj || this.pass) return;
        const g = this.geom(), { x, y } = pos(e), now = this.player.time;
        if (this.beatEdit) { if (this.beatLineAt(g, y, now) < 0 && this.laneAtX(g, x) >= 0) this.insertBeat(this.tAt(g, y, now)); return; }
        const n = this.noteAt(g, x, y, now); if (!n || n.lane < 2) return;
        const fresh = this.lastAdd && this.lastAdd.n === n && performance.now() - this.lastAdd.at < 700;
        if (fresh) { n.cym = true; } else { this.pushUndo(); n.cym = !n.cym; }
        this.changed();
      });
      cv.addEventListener('wheel', (e) => {
        e.preventDefault(); if (!this.proj) return;
        if (e.ctrlKey) { this.setZoom(this.zoom * Math.exp(-e.deltaY * 0.0015)); this.hooks.onZoom && this.hooks.onZoom(this.zoom); return; }
        if (this.pass) return;
        const dir = e.deltaY < 0 ? 1 : -1;
        const steps = Math.max(1, Math.min(4, Math.round(Math.abs(e.deltaY) / 100)));
        let t = this.player.time; for (let i = 0; i < steps; i++) t = this.stepTime(t, dir, e.shiftKey);
        this.player.seek(Math.max(0, t));
      }, { passive: false });
    }
    _erase(g, x, y, now) {
      const n = this.noteAt(g, x, y, now);
      if (n) { this.deleteNotes([n]); this.drag.erased++; this.dirty = true; }
    }
    setZoom(z) { this.zoom = Math.max(0.3, Math.min(4, z)); }
  }

  function fmt(t) { t = Math.max(0, t); const m = Math.floor(t / 60), s = t - m * 60; return `${m}:${s.toFixed(1).padStart(4, '0')}`; }
  G.HDEditor = Editor; G.HDfmt = fmt; G.HDPartNames = PART_NAMES;
})(window);
