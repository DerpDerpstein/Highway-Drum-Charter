/* Playback: the drum stem and the band stem as two <audio> elements kept in sync, with
   pitch-preserving slow-down. A smooth clock interpolates between currentTime updates.
   Metronome / note clicks are scheduled with Web Audio against that clock. */
(function (G) {
  'use strict';

  class Player {
    constructor() {
      this.drums = new Audio(); this.song = new Audio();
      for (const a of [this.drums, this.song]) { a.preload = 'auto'; a.preservesPitch = true; a.crossOrigin = 'anonymous'; }
      this.rate = 1; this.playing = false; this.duration = 0;
      this._anchorMedia = 0; this._anchorWall = performance.now();
      this.ctx = null; this.clickTimes = []; this.clickCursor = 0; this.onEnded = null;
      this.song.addEventListener('ended', () => { this.pause(); this.onEnded && this.onEnded(); });
      this.song.addEventListener('loadedmetadata', () => { this.duration = this.song.duration || this.duration; });
      setInterval(() => this._sync(), 200);
    }
    load(drumsUrl, songUrl) {
      this.pause();
      this.drums.src = drumsUrl; this.song.src = songUrl;
      return Promise.all([this.drums, this.song].map((a) => new Promise((res) => {
        if (a.readyState >= 1) return res();
        a.addEventListener('loadedmetadata', res, { once: true }); a.addEventListener('error', res, { once: true });
      })));
    }
    get time() {
      if (!this.playing) return this._anchorMedia;
      return this._anchorMedia + (performance.now() - this._anchorWall) / 1000 * this.rate;
    }
    /* media time at a given performance.now() timestamp (for key events) */
    timeAt(wall) {
      if (!this.playing) return this._anchorMedia;
      return this._anchorMedia + (wall - this._anchorWall) / 1000 * this.rate;
    }
    _reanchor() { this._anchorMedia = this.song.currentTime; this._anchorWall = performance.now(); }
    _sync() {
      if (!this.playing) return;
      // keep the smooth clock honest
      const media = this.song.currentTime, mine = this.time;
      if (Math.abs(media - mine) > 0.05) { this._anchorMedia = media; this._anchorWall = performance.now(); }
      else { this._anchorMedia = mine * 0.9 + media * 0.1; this._anchorWall = performance.now(); }
      if (Math.abs(this.drums.currentTime - media) > 0.035) this.drums.currentTime = media + 0.01;
    }
    async play() {
      if (this.playing) return;
      this.ensureCtx();
      for (const a of [this.drums, this.song]) a.playbackRate = this.rate;
      this.drums.currentTime = this.song.currentTime = this._anchorMedia;
      try { await Promise.all([this.song.play(), this.drums.play()]); } catch (e) { console.warn(e); }
      this._anchorMedia = this.song.currentTime; this._anchorWall = performance.now();
      this.playing = true; this._resetClicks();
    }
    pause() {
      if (!this.playing) { return; }
      const t = this.time; this.playing = false;
      this.song.pause(); this.drums.pause();
      this.seek(t);
    }
    seek(t) {
      t = Math.max(0, Math.min(t, (this.duration || 1e9) - 0.01));
      this._anchorMedia = t; this._anchorWall = performance.now();
      this.song.currentTime = t; this.drums.currentTime = t;
      this._resetClicks();
    }
    setRate(r) {
      const t = this.time; this.rate = r;
      for (const a of [this.drums, this.song]) a.playbackRate = r;
      this._anchorMedia = t; this._anchorWall = performance.now();
    }
    setVolumes(d, s) { this.drums.volume = d; this.song.volume = s; }

    /* ---- clicks ---- */
    ensureCtx() {
      if (!this.ctx) this.ctx = new (G.AudioContext || G.webkitAudioContext)({ latencyHint: 'interactive' });
      if (this.ctx.state === 'suspended') this.ctx.resume();
      return this.ctx;
    }
    click(at, hi, vol = 0.5) {
      const c = this.ensureCtx(); const o = c.createOscillator(), g = c.createGain();
      o.frequency.value = hi ? 1760 : 1100; o.type = 'square';
      g.gain.setValueAtTime(0.0001, at); g.gain.exponentialRampToValueAtTime(vol, at + 0.001); g.gain.exponentialRampToValueAtTime(0.0001, at + 0.05);
      o.connect(g).connect(c.destination); o.start(at); o.stop(at + 0.06);
    }
    /* list of {t, hi} to click while playing */
    setClicks(list) { this.clickTimes = list; this._resetClicks(); }
    _resetClicks() {
      const t = this.time; let lo = 0, hi = this.clickTimes.length;
      while (lo < hi) { const m = (lo + hi) >> 1; if (this.clickTimes[m].t < t) lo = m + 1; else hi = m; }
      this.clickCursor = lo;
    }
    /* call every frame */
    tick() {
      if (!this.playing || !this.ctx || !this.clickTimes.length) return;
      const now = this.time, ahead = 0.15 * this.rate;
      const lat = (this.ctx.outputLatency || 0) + (this.ctx.baseLatency || 0);
      while (this.clickCursor < this.clickTimes.length && this.clickTimes[this.clickCursor].t < now + ahead) {
        const c = this.clickTimes[this.clickCursor++];
        if (c.t < now - 0.02) continue;
        const at = this.ctx.currentTime + (c.t - now) / this.rate - lat * 0 ; // media elements share the output latency
        this.click(Math.max(this.ctx.currentTime, at), c.hi, c.vol || 0.45);
      }
    }
  }
  G.HDPlayer = Player;
})(window);
