/* Note sprites and colours, the same as Drum Chart Hero PC (js/renderer.js) so charts look identical. */
(function (G) {
  'use strict';
  const COLORS = { red: '#ff2b3a', yellow: '#ffd21a', blue: '#1f8fff', green: '#22d34a', kick: '#ff8c00' };
  // project lanes: 0 kick, 1 red, 2 yellow, 3 blue, 4 green
  const LANE_COLOR = [COLORS.kick, COLORS.red, COLORS.yellow, COLORS.blue, COLORS.green];
  const LANE_LABEL = ['KICK', 'SNARE', 'HI-HAT\nTOM 1', 'RIDE\nTOM 2', 'CRASH\nFLOOR'];

  function mkCanvas(w, h) { const c = document.createElement('canvas'); c.width = w; c.height = h; return c; }
  function shade(hex, f) {
    const n = parseInt(hex.slice(1), 16); let r = n >> 16, g = (n >> 8) & 255, b = n & 255;
    if (f >= 0) { r += (255 - r) * f; g += (255 - g) * f; b += (255 - b) * f; } else { r *= 1 + f; g *= 1 + f; b *= 1 + f; }
    return `rgb(${r | 0},${g | 0},${b | 0})`;
  }
  function rgba(hex, a) { const n = parseInt(hex.slice(1), 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; }
  function rr(ctx, x, y, w, h, r) { ctx.beginPath(); ctx.roundRect ? ctx.roundRect(x, y, w, h, r) : ctx.rect(x, y, w, h); }

  const SW = 256, SH = 112;
  function tomSprite(col, accent) {
    const c = mkCanvas(SW, SH), x = c.getContext('2d');
    const pad = 10, w = SW - pad * 2, h = SH - pad * 2;
    if (accent) { x.shadowColor = '#fff'; x.shadowBlur = 14; }
    rr(x, pad, pad, w, h, h / 2); x.fillStyle = '#0b0b10'; x.fill(); x.shadowBlur = 0;
    const g = x.createLinearGradient(0, pad, 0, pad + h);
    g.addColorStop(0, shade(col, 0.35)); g.addColorStop(0.45, col); g.addColorStop(1, shade(col, -0.45));
    rr(x, pad + 5, pad + 5, w - 10, h - 10, (h - 10) / 2); x.fillStyle = g; x.fill();
    x.globalAlpha = 0.55; rr(x, pad + 22, pad + 10, w - 44, h * 0.28, h * 0.14); x.fillStyle = '#fff'; x.fill(); x.globalAlpha = 1;
    x.lineWidth = accent ? 7 : 4; x.strokeStyle = accent ? '#ffffff' : 'rgba(255,255,255,0.85)';
    rr(x, pad + 3, pad + 3, w - 6, h - 6, (h - 6) / 2); x.stroke();
    return c;
  }
  function cymbalSprite(col, accent) {
    const c = mkCanvas(SW, SH), x = c.getContext('2d');
    const path = (k) => {
      x.beginPath();
      x.moveTo(6 + k, SH * 0.52); x.lineTo(SW * 0.2 + k * 0.6, 8 + k); x.lineTo(SW * 0.8 - k * 0.6, 8 + k);
      x.lineTo(SW - 6 - k, SH * 0.52); x.lineTo(SW * 0.8 - k * 0.6, SH - 8 - k); x.lineTo(SW * 0.2 + k * 0.6, SH - 8 - k); x.closePath();
    };
    if (accent) { x.shadowColor = '#fff'; x.shadowBlur = 14; }
    path(0); x.fillStyle = '#0b0b10'; x.fill(); x.shadowBlur = 0;
    const g = x.createLinearGradient(0, 8, 0, SH - 8);
    g.addColorStop(0, shade(col, 0.4)); g.addColorStop(0.5, col); g.addColorStop(1, shade(col, -0.5));
    path(6); x.fillStyle = g; x.fill();
    const cg = x.createRadialGradient(SW / 2, SH * 0.45, 2, SW / 2, SH * 0.5, SW * 0.22);
    cg.addColorStop(0, 'rgba(255,255,255,0.95)'); cg.addColorStop(0.35, 'rgba(255,255,255,0.55)'); cg.addColorStop(1, 'rgba(255,255,255,0)');
    x.fillStyle = cg; x.beginPath(); x.ellipse(SW / 2, SH * 0.5, SW * 0.26, SH * 0.3, 0, 0, Math.PI * 2); x.fill();
    x.lineWidth = accent ? 7 : 4; x.strokeStyle = accent ? '#fff' : 'rgba(255,255,255,0.9)'; path(3); x.stroke();
    return c;
  }
  function kickSprite(col) {
    const W = 1024, H = 52; const c = mkCanvas(W, H), x = c.getContext('2d');
    rr(x, 2, 2, W - 4, H - 4, H / 2); x.fillStyle = '#0b0b10'; x.fill();
    const g = x.createLinearGradient(0, 0, 0, H); g.addColorStop(0, shade(col, 0.45)); g.addColorStop(0.5, col); g.addColorStop(1, shade(col, -0.5));
    rr(x, 7, 7, W - 14, H - 14, (H - 14) / 2); x.fillStyle = g; x.fill();
    x.globalAlpha = 0.5; rr(x, 30, 10, W - 60, 10, 5); x.fillStyle = '#fff'; x.fill(); x.globalAlpha = 1;
    x.lineWidth = 3; x.strokeStyle = 'rgba(255,255,255,0.8)'; rr(x, 5, 5, W - 10, H - 10, (H - 10) / 2); x.stroke();
    return c;
  }
  function padSprite(col) {
    const c = mkCanvas(SW, SH), x = c.getContext('2d');
    const pad = 8, w = SW - pad * 2, h = SH - pad * 2;
    rr(x, pad, pad, w, h, h / 2); x.fillStyle = 'rgba(0,0,0,0.65)'; x.fill();
    x.lineWidth = 9; x.strokeStyle = col; rr(x, pad + 5, pad + 5, w - 10, h - 10, (h - 10) / 2); x.stroke();
    x.lineWidth = 2; x.strokeStyle = 'rgba(255,255,255,0.6)'; rr(x, pad + 12, pad + 12, w - 24, h - 24, (h - 24) / 2); x.stroke();
    return c;
  }
  const cache = new Map();
  function sprite(key, make) { if (!cache.has(key)) cache.set(key, make()); return cache.get(key); }

  G.HDSprites = { COLORS, LANE_COLOR, LANE_LABEL, SW, SH, tomSprite, cymbalSprite, kickSprite, padSprite, sprite, rgba, shade, rr };
})(window);
