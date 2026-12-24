/* Screens, panels and keyboard for Highway Drum Charter. */
(function (G) {
  'use strict';
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => [...(r || document).querySelectorAll(s)];
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const api = async (path, opts = {}) => {
    const r = await fetch(path, { headers: opts.body && !(opts.body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}, ...opts, body: opts.body && !(opts.body instanceof FormData) ? JSON.stringify(opts.body) : opts.body });
    if (!r.ok) { let m = r.statusText; try { const j = await r.json(); m = j.detail || m; } catch (e) { /* */ } const err = new Error(m); err.status = r.status; throw err; }
    return r.json();
  };

  let settings = {};
  const player = new G.HDPlayer();
  let toastTimer = 0;
  function toast(s) { const t = $('#toast'); t.textContent = s; t.classList.add('on'); clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove('on'), 3200); }
  let saveTimer = 0;
  const ed = new G.HDEditor($('#hw'), player, {
    toast,
    onChange: () => { $('#saveState').textContent = 'Saving…'; clearTimeout(saveTimer); saveTimer = setTimeout(saveNow, 1200); updateSel(); updateBeatSummary(); },
    onSel: () => updateSel(),
    onPass: (p) => passUi(p),
    onFrame: (t) => frame(t),
    onZoom: (z) => { $('#zoom').value = z; saveSetting({ zoom: z }); },
    getBpb: () => +$('#bpb').value,
  });
  let current = null; // project id
  G.__ed = ed; G.__player = player;

  /* ============================================================ library */
  async function refreshLibrary() {
    let list = [];
    try { list = await api('/api/projects'); } catch (e) { $('#songs').innerHTML = `<div class="err">Can't reach the charter: ${esc(e.message)}</div>`; return; }
    const jobs = await api('/api/jobs').catch(() => []);
    const jobBy = Object.fromEntries(jobs.map((j) => [j.pid, j]));
    $('#libCount').textContent = list.length ? `${list.length} song${list.length > 1 ? 's' : ''}` : '';
    if (!list.length) { $('#songs').innerHTML = '<div class="muted">No charts yet. Add an MP3 or paste a YouTube link above.</div>'; return; }
    $('#songs').innerHTML = list.map((p) => {
      const j = jobBy[p.id];
      const pic = p.art ? `<img src="/api/projects/${p.id}/file/album.jpg?${p.art}" alt="">` : '<div class="noart">🥁</div>';
      const art = `<div class="songart${p.art ? '' : ' empty'}" data-art="${p.id}" title="Click to choose album art, or drop a picture on this song">${pic}<i>${p.art ? 'Change art' : '＋ Add art'}</i></div>`;
      let status = '';
      if (p.status === 'processing') {
        const pr = j ? Math.round(j.progress * 100) : 0;
        status = `<div class="meta">${esc(j ? (j.state === 'queued' ? 'Waiting in line…' : j.stage) : 'Starting…')} ${j && j.state === 'running' ? pr + '%' : ''}</div><div class="bar"><i style="width:${pr}%"></i></div>`;
      } else if (p.status === 'error') {
        status = `<div class="err">${esc(p.error || 'Something went wrong')}</div>`;
      } else {
        status = `<div class="meta">${p.notes} notes · ${fmtDur(p.duration)}${p.kind === 'stems' ? ' · 3 tracks' : ''}${p.exported ? ' · exported ✓' : ''}</div>`;
      }
      const acts = p.status === 'ready' ? `<button class="btn primary" data-open="${p.id}">Open</button>`
        : p.status === 'error' ? `<button class="btn" data-rerun="${p.id}">Try again</button>` : '';
      return `<div class="song" data-id="${p.id}">${art}<div class="info"><div class="t">${esc(p.title || 'Untitled')}</div><div class="a">${esc(p.artist || '')}</div>${status}</div>
        <div class="acts">${acts}<button class="btn danger" data-del="${p.id}" title="Delete this chart">✕</button></div></div>`;
    }).join('');
    const busy = list.some((p) => p.status === 'processing');
    clearTimeout(refreshLibrary.t);
    if (busy && $('#library').classList.contains('on')) refreshLibrary.t = setTimeout(refreshLibrary, 1500);
  }
  function fmtDur(s) { if (!s) return ''; const m = Math.floor(s / 60); return `${m}:${String(Math.round(s % 60)).padStart(2, '0')}`; }

  $('#songs').addEventListener('click', async (e) => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.open) openProject(b.dataset.open);
    if (b.dataset.rerun) { await api(`/api/projects/${b.dataset.rerun}/rerun`, { method: 'POST' }); refreshLibrary(); }
    if (b.dataset.del) {
      if (await confirmBox('Delete this chart?', 'The project and its stems are removed. Exported .sng files are kept.')) {
        await api(`/api/projects/${b.dataset.del}`, { method: 'DELETE' }); refreshLibrary();
      }
    }
  });
  /* ---- album art: click a song's picture, or drop a picture on the song ---- */
  const isPic = (f) => f.type.startsWith('image/');
  async function setArt(id, f) {
    const fd = new FormData(); fd.append('file', f);
    try { await api(`/api/projects/${id}/art`, { method: 'POST', body: fd }); toast('Album art saved. Export the song to put it in the .sng'); return true; } catch (e) { toast('Album art not saved: ' + e.message); return false; }
  }
  // one lasting file input: the cards are redrawn while a song is charting
  let artFor = null;
  const songArtIn = $('#songArtIn');
  $('#songs').addEventListener('click', (e) => { const a = e.target.closest('.songart'); if (a) { artFor = a.dataset.art; songArtIn.click(); } });
  songArtIn.addEventListener('change', async () => { const f = songArtIn.files[0]; if (f && artFor) await setArt(artFor, f); songArtIn.value = ''; refreshLibrary(); });
  $('#songs').addEventListener('dragover', (e) => { const s = e.target.closest('.song'); $$('.song.over').forEach((x) => x !== s && x.classList.remove('over')); if (s && [...e.dataTransfer.items].some((i) => i.type.startsWith('image/'))) s.classList.add('over'); });
  $('#songs').addEventListener('dragleave', (e) => { const s = e.target.closest('.song'); if (s && !s.contains(e.relatedTarget)) s.classList.remove('over'); });
  $('#songs').addEventListener('drop', async (e) => {
    $$('.song.over').forEach((x) => x.classList.remove('over'));
    const s = e.target.closest('.song'), f = [...e.dataTransfer.files].find(isPic); if (!s || !f) return;
    e.preventDefault(); e.stopPropagation(); drop.classList.remove('over'); await setArt(s.dataset.id, f); refreshLibrary();
  });
  async function uploadFiles(files) {
    if (files.some(isPic)) toast('To add album art, drop the picture on a song');
    files = files.filter((f) => !isPic(f)); if (!files.length) return;
    for (const f of files) {
      const fd = new FormData(); fd.append('file', f);
      toast('Uploading ' + f.name);
      try { await api('/api/projects/upload', { method: 'POST', body: fd }); } catch (e) { toast('Upload failed: ' + e.message); }
    }
    refreshLibrary();
  }
  $('#fileIn').addEventListener('change', (e) => { uploadFiles([...e.target.files]); e.target.value = ''; });
  const drop = $('#drop');
  ['dragenter', 'dragover'].forEach((ev) => document.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach((ev) => document.addEventListener(ev, (e) => { e.preventDefault(); if (ev === 'drop' || !e.relatedTarget) drop.classList.remove('over'); }));
  document.addEventListener('drop', (e) => { if ($('#library').classList.contains('on') && e.dataTransfer.files.length) uploadFiles([...e.dataTransfer.files]); });

  /* ---- Soundslice: full mix + drumless + drums only ---- */
  const slice = { full: null, band: null, drums: null };
  let autoTitle = '';
  const ROLE_RX = [['band', /drum\s*-?less|(no|without|minus)\s+drums?|backing(\s+track)?/gi], ['drums', /(isolated\s+)?drums?\s+only|only\s+drums?|isolated\s+drums?|drum\s+(track|stem)|drums?\s+solo/gi], ['full', /play\s*-?\s*through|full\s+(mix|song|track)|with\s+drums/gi]];
  const plainName = (n) => n.replace(/\.[a-z0-9]{2,4}$/i, '').replace(/[_\s]+/g, ' ').trim();
  const guessRole = (n) => (ROLE_RX.find(([, rx]) => plainName(n).search(rx) >= 0) || [])[0];
  function guessTitle() {
    return Object.values(slice).filter(Boolean).map((f) => ROLE_RX.reduce((s, [, rx]) => s.replace(rx, ' '), plainName(f.name))
      .replace(/\b(no|with|without)\s+click\b/gi, ' ').replace(/[([]\s*[)\]]/g, ' ').replace(/\s+/g, ' ').replace(/^[ \-–_.,]+|[ \-–_.,]+$/g, ''))
      .reduce((a, b) => (b.length > a.length ? b : a), '');
  }
  function sliceUi() {
    $$('#slice .slot').forEach((el) => { const f = slice[el.dataset.role]; el.classList.toggle('filled', !!f); $('.fname', el).textContent = f ? '✓ ' + f.name : 'Click or drop here'; });
    const t = $('#sliceTitle'); if (!t.value || t.value === autoTitle) t.value = autoTitle = guessTitle();
    $('#btnSlice').disabled = !(slice.full && slice.band && slice.drums);
  }
  /* several files at once: sort them by name, then fill what is left in order */
  let slicePic = null;
  function setSlicePic(f) {
    const el = $('#sliceArt'), img = $('img', el); if (img.src) URL.revokeObjectURL(img.src);
    $('#sliceMsg').textContent = ''; slicePic = f; el.classList.toggle('filled', !!f); $('span', el).textContent = f ? 'Change art' : '＋ Album art';
    if (f) img.src = URL.createObjectURL(f); else img.removeAttribute('src');
  }
  $('#sliceArtIn').addEventListener('change', (e) => { if (e.target.files[0]) setSlicePic(e.target.files[0]); e.target.value = ''; });
  function sliceAdd(files, role) {
    const pic = files.find(isPic); if (pic) setSlicePic(pic);
    files = files.filter((f) => !isPic(f)); if (!files.length) return;
    files = files.slice(0, 3);
    if (files.length === 1 && role) slice[role] = files[0];
    else {
      if (files.length === 3) slice.full = slice.band = slice.drums = null;
      const left = [], used = new Set();
      for (const f of files) { const r = guessRole(f.name); if (r && !used.has(r)) { slice[r] = f; used.add(r); } else left.push(f); }
      for (const f of left) { const r = ['full', 'band', 'drums'].find((k) => !slice[k]); if (r) slice[r] = f; }
      if (left.length) toast('Check that each file is in the right box');
    }
    sliceUi();
  }
  $('#sliceAll').addEventListener('change', (e) => { sliceAdd([...e.target.files]); e.target.value = ''; });
  $$('#slice .slot').forEach((el) => $('input', el).addEventListener('change', (e) => { if (e.target.files.length) sliceAdd([...e.target.files], el.dataset.role); e.target.value = ''; }));
  $('#slice').addEventListener('dragover', (e) => { e.preventDefault(); e.stopPropagation(); drop.classList.remove('over'); $('#slice').classList.add('over'); });
  $('#slice').addEventListener('dragleave', (e) => { if (!$('#slice').contains(e.relatedTarget)) $('#slice').classList.remove('over'); });
  $('#slice').addEventListener('drop', (e) => {
    e.preventDefault(); e.stopPropagation(); $('#slice').classList.remove('over'); drop.classList.remove('over');
    const slot = e.target.closest('.slot'); if (e.dataTransfer.files.length) sliceAdd([...e.dataTransfer.files], slot && slot.dataset.role);
  });
  $('#btnSlice').addEventListener('click', async () => {
    const b = $('#btnSlice'); if (b.disabled) return;
    const fd = new FormData(); for (const k of ['full', 'band', 'drums']) fd.append(k, slice[k]);
    fd.append('title', $('#sliceTitle').value); fd.append('artist', $('#sliceArtist').value);
    if (slicePic) fd.append('picture', slicePic);
    b.disabled = true; b.textContent = 'Uploading…'; $('#sliceMsg').textContent = '';
    try {
      await api('/api/projects/stems', { method: 'POST', body: fd });
      slice.full = slice.band = slice.drums = null; setSlicePic(null); autoTitle = ''; $('#sliceTitle').value = ''; $('#sliceArtist').value = '';
    } catch (e) {
      if (e.status === 404 || e.status === 405) { $('#oldCopy').hidden = false; $('#sliceMsg').textContent = 'Not started: an older copy of the app is still running. Close every black “Highway Drum Charter” window, then start the app again.'; }
      else $('#sliceMsg').textContent = 'Not started: ' + (e.status ? e.message : 'can’t reach the app, or one of the files was moved or changed. Is the black window still open?');
    }
    b.textContent = 'Chart it'; sliceUi(); refreshLibrary();
  });
  sliceUi();

  $('#btnYt').addEventListener('click', async () => {
    const url = $('#ytUrl').value.trim(); if (!url) return toast('Paste a YouTube link first');
    try { await api('/api/projects/youtube', { method: 'POST', body: { url } }); $('#ytUrl').value = ''; refreshLibrary(); } catch (e) { toast(e.message); }
  });
  $('#ytUrl').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('#btnYt').click(); });

  /* ============================================================ editor */
  async function openProject(id) {
    const [proj, wave] = await Promise.all([api(`/api/projects/${id}`), api(`/api/projects/${id}/file/waveform.json`).catch(() => null)]);
    current = id;
    await api(`/api/projects/${id}/backup`, { method: 'POST' }).catch(() => {});
    show('editor');
    await player.load(`/api/projects/${id}/file/drums.ogg?${proj.created}`, `/api/projects/${id}/file/song.ogg?${proj.created}`);
    player.duration = proj.duration || player.duration;
    player.seek(0);
    ed.load(proj, wave);
    ed.opts.metro = $('#optMetro').checked; ed.opts.hitSounds = $('#optHitSounds').checked; ed.refreshClicks();
    setHead(proj);
    buildSens(proj.sens || {});
    updateBeatSummary(); updateSel();
    $('#exportInfo').textContent = proj.exported ? `Last export: ${proj.exported.path}` : '';
    $('#saveState').textContent = 'All changes saved';
    $('#aiInfo').textContent = stemsInfo(proj.stems);
  }
  function stemsInfo(s) {
    if (!s) return '';
    const how = Object.values(s.method).every((m) => m === 'click and music agree') ? 'by the click, and the music confirms it' : Object.values(s.method).every((m) => m === 'music') ? 'by the music (no click found)' : 'by the click and the music';
    return ['Charted from the real drum track.', `Tracks lined up ${how}.`, ...s.notes].join(' ');
  }
  function setHead(proj) {
    $('#edTitle').textContent = proj.meta.title || 'Untitled'; $('#edArtist').textContent = proj.meta.artist || '';
    const img = $('#edArt'); img.src = `/api/projects/${proj.id}/file/album.jpg?${Date.now()}`; img.style.visibility = 'hidden'; img.onload = () => { img.style.visibility = 'visible'; };
  }
  async function saveNow() {
    if (!current || !ed.proj) return;
    try {
      await api(`/api/projects/${current}`, { method: 'PUT', body: { ...ed.exportData(), meta: ed.proj.meta, sens: ed.proj.sens } });
      ed.dirty = false; $('#saveState').textContent = 'All changes saved';
    } catch (e) { $('#saveState').textContent = 'Save failed: ' + e.message; }
  }
  $('#btnBack').addEventListener('click', async () => { if (ed.pass) ed.finishPass(false); player.pause(); clearTimeout(saveTimer); await saveNow(); current = null; ed.proj = null; show('library'); refreshLibrary(); });
  G.addEventListener('beforeunload', () => { if (ed.dirty && current && ed.proj) fetch(`/api/projects/${current}`, { method: 'PUT', keepalive: true, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...ed.exportData(), meta: ed.proj.meta }) }); });

  function show(v) { $$('.view').forEach((x) => x.classList.toggle('on', x.id === v)); }

  // transport
  const togglePlay = () => { if (ed.pass) return; if (player.playing) player.pause(); else player.play(); };
  $('#btnPlay').addEventListener('click', togglePlay);
  $('#hw').addEventListener('mousedown', () => document.activeElement && document.activeElement.blur && document.activeElement.blur());
  let seeking = false;
  $('#seek').addEventListener('input', (e) => { seeking = true; player.seek(e.target.value / 1000 * (player.duration || 1)); });
  $('#seek').addEventListener('change', () => { seeking = false; });
  function frame(t) {
    $('#tNow').textContent = G.HDfmt(t); $('#tBar').textContent = ed.barLabel(t);
    if (!seeking && player.duration) $('#seek').value = Math.round(t / player.duration * 1000);
    $('#btnPlay').textContent = player.playing ? '⏸ Pause' : '▶ Play';
    if (ed.pass && player.duration && t >= player.duration - 0.05) ed.finishPass(true);
  }
  player.onEnded = () => { if (ed.pass) ed.finishPass(true); };

  function segInit(id, value, onPick) {
    const seg = $(id); const set = (v) => $$('button', seg).forEach((b) => b.classList.toggle('on', b.dataset.v === String(v)));
    set(value); seg.addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b) return; set(b.dataset.v); onPick(b.dataset.v); });
    return set;
  }
  function saveSetting(o) { Object.assign(settings, o); clearTimeout(saveSetting.t); saveSetting.t = setTimeout(() => api('/api/settings', { method: 'PUT', body: settings }).catch(() => {}), 500); }

  // tabs
  $('#tabs').addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b) return; $$('#tabs button').forEach((x) => x.classList.toggle('on', x === b)); $$('.tab').forEach((t) => t.classList.toggle('on', t.dataset.tab === b.dataset.tab)); ed.beatEdit = b.dataset.tab === 'beat' && $('#optEditBeats').checked; });

  // edit tab
  $('#btnUndo').addEventListener('click', () => ed.undo()); $('#btnRedo').addEventListener('click', () => ed.redo());
  $('#btnResnap').addEventListener('click', () => ed.resnap());
  function updateSel() {
    const n = ed.sel.size;
    $('#selInfo').textContent = n ? `${n} note${n > 1 ? 's' : ''} selected · Del to delete · C for tom ↔ cymbal` : `${ed.notes.length} notes in the chart`;
  }
  $('#btnExport').addEventListener('click', () => doExport(false));
  async function doExport(overwrite) {
    clearTimeout(saveTimer); await saveNow();
    try {
      const r = await api(`/api/projects/${current}/export`, { method: 'POST', body: { overwrite } });
      if (r.exists) { if (await confirmBox('Replace the existing file?', r.path)) return doExport(true); return; }
      $('#exportInfo').textContent = `Saved ${r.path}`; toast('Exported ✓ ' + r.path.split(/[\\/]/).pop());
    } catch (e) { toast('Export failed: ' + e.message); }
  }

  // tap tab
  $('#passStopKeep').addEventListener('click', (e) => { e.target.blur(); ed.finishPass(true); });
  $('#passStopCancel').addEventListener('click', (e) => { e.target.blur(); ed.finishPass(false); });
  $('#passList').addEventListener('click', (e) => { const b = e.target.closest('.pass'); if (b) { b.blur(); ed.startPass(+b.dataset.part); } });
  function passUi(p) {
    $$('.pass').forEach((b) => b.classList.toggle('on', !!p && +b.dataset.part === p.part));
    $('#passStop').style.display = p ? '' : 'none';
    const bn = $('#passBanner');
    if (!p) { bn.classList.remove('on'); return; }
    const keys = p.part === 5 ? 'Tap <kbd>Space</kbd> on every beat' : p.part >= 2 ? '<kbd>Space</kbd>/<kbd>F</kbd> cymbal · <kbd>J</kbd> tom' : 'Tap <kbd>Space</kbd> on every hit';
    bn.innerHTML = `● TAPPING ${esc(G.HDPartNames[p.part].toUpperCase())} — ${keys}<div class="row" style="justify-content:center;margin-top:8px"><button class="btn primary" id="passKeep">✓ Stop &amp; save taps <kbd>Enter</kbd></button><button class="btn" id="passCancel">✕ Cancel <kbd>Esc</kbd></button></div>`;
    $('#passKeep').onclick = (e) => { e.target.blur(); ed.finishPass(true); };
    $('#passCancel').onclick = (e) => { e.target.blur(); ed.finishPass(false); };
    bn.classList.add('on');
  }
  $('#btnCalib').addEventListener('click', () => { $('#mCalib').classList.add('on'); $('#calibOut').textContent = 'Press Start'; });
  $('#btnCalibGo').addEventListener('click', (e) => { e.target.blur(); runCalibration(); });
  let calib = null;
  function runCalibration() {
    const ctx = player.ensureCtx(); const start = ctx.currentTime + 0.6, per = 0.5, clicks = [];
    for (let i = 0; i < 20; i++) { player.click(start + i * per, i % 4 === 0, 0.5); clicks.push(start + i * per); }
    const ts = ctx.getOutputTimestamp ? ctx.getOutputTimestamp() : null;
    const toPerf = (ct) => ts && ts.performanceTime ? ts.performanceTime + (ct - ts.contextTime) * 1000 : performance.now() + (ct - ctx.currentTime) * 1000 + ((ctx.outputLatency || 0) + (ctx.baseLatency || 0)) * 1000;
    calib = { clicks: clicks.slice(4).map(toPerf), taps: [] };
    $('#calibOut').textContent = '1 · 2 · 3 · 4 … then tap';
    setTimeout(() => {
      const c = calib; calib = null; if (!c) return;
      const d = c.taps.map((t) => { let best = 1e9; for (const k of c.clicks) if (Math.abs(t - k) < Math.abs(best)) best = t - k; return best; }).filter((x) => Math.abs(x) < 250).sort((a, b) => a - b);
      if (d.length < 8) { $('#calibOut').textContent = 'Not enough taps — try again'; return; }
      const med = Math.round(d[d.length >> 1]);
      $('#calibOut').textContent = `Your taps are ${Math.abs(med)} ms ${med >= 0 ? 'late' : 'early'} → saved`;
      setTapOff(med);
    }, (0.6 + 20 * per + 0.6) * 1000);
  }
  function setTapOff(v) { ed.opts.tapOffsetMs = +v; $('#tapOff').value = v; $('#tapOffV').textContent = `${v > 0 ? '+' : ''}${v} ms`; saveSetting({ tap_offset_ms: +v }); }
  $('#tapOff').addEventListener('input', (e) => setTapOff(+e.target.value));

  // beat tab
  $('#optEditBeats').addEventListener('change', (e) => { ed.beatEdit = e.target.checked; ed.selBeat = -1; });
  $('#btnDownbeat').addEventListener('click', () => ed.barStartsAt(ed.selBeat, +$('#bpb').value));
  $('#btnTapBeats').addEventListener('click', (e) => { e.target.blur(); ed.startPass(5); });
  $('#btnShiftEarly').addEventListener('click', () => ed.shiftAllBeats(-0.005));
  $('#btnShiftLate').addEventListener('click', () => ed.shiftAllBeats(0.005));
  $('#btnResnapAll').addEventListener('click', () => ed.resnap(ed.notes.slice()));
  function updateBeatSummary() {
    if (!ed.proj) return; const i = ed.proj.beat_info || {};
    const mode = { steady: 'steady tempo (recorded to a click)', 'follows band': 'follows the band (no click)', mixed: 'partly steady, partly free', fallback: 'not found (120 BPM placeholder)' }[i.mode] || i.mode || '';
    const b = ed.beats; const bpm = b.length > 2 ? (60 / ((b[b.length - 1] - b[0]) / (b.length - 1))).toFixed(1) : '?';
    $('#beatSummary').innerHTML = `<b>${b.length}</b> beats, <b>${ed.measures.length}</b> bars, about <b>${bpm} BPM</b>.<br>The AI found ${esc(mode)}. Turn on the metronome to check it.`;
  }

  // AI tab
  const SENS = [['kick', 'Kick'], ['snare', 'Snare'], ['tom', 'Toms'], ['hihat', 'Hi-hat'], ['cymbal', 'Ride / crash']];
  function buildSens(s) {
    $('#sensRows').innerHTML = SENS.map(([k, label]) => `<label class="sensrow"><input type="checkbox" data-k="${k}"><span>${label}</span><input type="range" min="0" max="1" step="0.05" value="${s[k] ?? 0.5}" data-s="${k}"><span data-v="${k}"></span></label>`).join('');
    const upd = () => $$('[data-s]').forEach((r) => { $(`[data-v="${r.dataset.s}"]`).textContent = Math.round(r.value * 100); });
    $$('[data-s]').forEach((r) => r.addEventListener('input', upd)); upd();
  }
  const inCat = (n, k) => (k === 'kick' ? n.lane === 0 : k === 'snare' ? n.lane === 1 : k === 'tom' ? n.lane >= 2 && !n.cym : k === 'hihat' ? n.lane === 2 && n.cym : n.lane >= 3 && n.cym);
  $('#btnRedetect').addEventListener('click', async () => {
    const cats = $$('#sensRows input[type=checkbox]').filter((c) => c.checked).map((c) => c.dataset.k);
    if (!cats.length) return toast('Tick the parts to re-detect');
    const sens = Object.fromEntries($$('[data-s]').map((r) => [r.dataset.s, +r.value]));
    clearTimeout(saveTimer); await saveNow();
    $('#aiInfo').textContent = 'Re-detecting…';
    try {
      const r = await api(`/api/projects/${current}/redetect`, { method: 'POST', body: { sens } });
      ed.pushUndo();
      const before = ed.notes.length;
      ed.notes = ed.notes.filter((n) => !cats.some((k) => inCat(n, k)));
      const add = r.notes.filter((n) => cats.some((k) => inCat(n, k)));
      ed.notes.push(...add.map((n) => ({ t: n.t, lane: n.lane, cym: n.cym })));
      ed.proj.sens = { ...(ed.proj.sens || {}), ...sens }; ed.sel.clear(); ed.changed();
      $('#aiInfo').textContent = `Replaced ${cats.join(', ')}: now ${ed.notes.length} notes (was ${before}). Undo with Ctrl+Z.`;
    } catch (e) { $('#aiInfo').textContent = 'Failed: ' + e.message; }
  });
  $('#btnResetAi').addEventListener('click', async () => {
    if (!(await confirmBox('Go back to the AI chart?', 'All your note edits are replaced by what the AI first charted. You can still undo.'))) return;
    ed.pushUndo(); ed.notes = (ed.proj.ai_notes || []).map((n) => ({ ...n })); ed.sel.clear(); ed.changed();
  });

  // left panel options
  function setVol() { const d = +$('#volDrums').value, s = +$('#volSong').value; player.setVolumes(d, s); $('#volDrumsV').textContent = Math.round(d * 100) + '%'; $('#volSongV').textContent = Math.round(s * 100) + '%'; saveSetting({ drums_volume: d, song_volume: s }); }
  $('#volDrums').addEventListener('input', setVol); $('#volSong').addEventListener('input', setVol);
  $('#optMetro').addEventListener('change', (e) => { ed.opts.metro = e.target.checked; ed.refreshClicks(); saveSetting({ metronome: e.target.checked }); });
  $('#optHitSounds').addEventListener('change', (e) => { ed.opts.hitSounds = e.target.checked; ed.refreshClicks(); });
  $('#zoom').addEventListener('input', (e) => { ed.setZoom(+e.target.value); saveSetting({ zoom: +e.target.value }); });
  $('#optPreroll').addEventListener('change', (e) => { ed.opts.preroll = e.target.checked; });
  $('#optShowOld').addEventListener('change', (e) => { ed.opts.showOld = e.target.checked; });
  $('#optSnapTaps').addEventListener('change', (e) => { ed.opts.snapTaps = e.target.checked; });

  /* ============================================================ dialogs */
  $$('.modal').forEach((m) => m.addEventListener('click', (e) => { if (e.target === m || e.target.hasAttribute('data-close')) m.classList.remove('on'); }));
  function confirmBox(title, text) {
    return new Promise((res) => {
      const m = $('#mConfirm'); $('#cfTitle').textContent = title; $('#cfText').textContent = text; m.classList.add('on');
      const ok = $('#cfOk'); const done = (v) => { m.classList.remove('on'); ok.onclick = null; m.removeEventListener('click', cancel); res(v); };
      const cancel = (e) => { if (e.target === m || e.target.hasAttribute('data-close')) done(false); };
      ok.onclick = () => done(true); m.addEventListener('click', cancel);
    });
  }
  $('#btnInfo').addEventListener('click', () => {
    $$('#mInfo [data-k]').forEach((i) => { i.value = ed.proj.meta[i.dataset.k] ?? ''; });
    $('#mInfo').classList.add('on');
  });
  $('#edArtIn').addEventListener('change', async (e) => { const f = e.target.files[0]; e.target.value = ''; if (f && current && await setArt(current, f)) setHead(ed.proj); });
  $('#btnPreviewHere').addEventListener('click', () => { $('#mInfo [data-k="preview_start"]').value = player.time.toFixed(1); });
  $('#btnInfoSave').addEventListener('click', async () => {
    $$('#mInfo [data-k]').forEach((i) => { ed.proj.meta[i.dataset.k] = i.dataset.k === 'preview_start' ? +i.value || 0 : i.value.trim(); });
    const f = $('#artIn').files[0];
    if (f) { const fd = new FormData(); fd.append('file', f); await api(`/api/projects/${current}/art`, { method: 'POST', body: fd }).catch((e) => toast(e.message)); $('#artIn').value = ''; }
    await saveNow(); setHead(ed.proj); $('#mInfo').classList.remove('on');
  });
  $('#btnSettings').addEventListener('click', () => { $('#setOut').value = settings.output_dir || ''; $('#setCharter').value = settings.charter || ''; $('#mSettings').classList.add('on'); });
  $('#btnSetSave').addEventListener('click', async () => {
    settings = await api('/api/settings', { method: 'PUT', body: { ...settings, output_dir: $('#setOut').value.trim(), charter: $('#setCharter').value.trim() } });
    $('#mSettings').classList.remove('on'); toast('Settings saved');
  });
  $('#btnOpenOut').addEventListener('click', () => api('/api/open-folder', { method: 'POST', body: { path: $('#setOut').value.trim() } }));

  /* ============================================================ keyboard */
  document.addEventListener('keydown', (e) => {
    if (calib && e.code === 'Space') { e.preventDefault(); if (!e.repeat) calib.taps.push(e.timeStamp); return; }
    if ($('.modal.on')) { if (e.key === 'Escape') $$('.modal.on').forEach((m) => m.classList.remove('on')); return; }
    if (!$('#editor').classList.contains('on')) return;
    const tag = (document.activeElement && document.activeElement.tagName) || '';
    if ((tag === 'INPUT' && !['range', 'checkbox'].includes(document.activeElement.type)) || tag === 'TEXTAREA' || tag === 'SELECT') return;
    if (ed.pass) {
      const k = e.key.toLowerCase();
      if (e.key === 'Enter') { e.preventDefault(); ed.finishPass(true); return; }
      if (e.key === 'Escape') { e.preventDefault(); ed.finishPass(false); return; }
      if (e.code === 'Space' || k === 'f' || k === 'j') { e.preventDefault(); if (!e.repeat) ed.tap(e, e.code === 'Space' ? 'space' : k); }
      return;
    }
    const ctrl = e.ctrlKey || e.metaKey;
    if (e.code === 'Space') { e.preventDefault(); togglePlay(); return; }
    if (ctrl && e.key.toLowerCase() === 'z') { e.preventDefault(); e.shiftKey ? ed.redo() : ed.undo(); return; }
    if (ctrl && e.key.toLowerCase() === 'y') { e.preventDefault(); ed.redo(); return; }
    if (ctrl && e.key.toLowerCase() === 'a') { e.preventDefault(); ed.selectAll(); return; }
    if (ctrl && e.key.toLowerCase() === 's') { e.preventDefault(); saveNow(); return; }
    if (e.key === 'Delete' || e.key === 'Backspace') { e.preventDefault(); ed.deleteSelected(); return; }
    if (e.key.toLowerCase() === 'c' && !ctrl) { ed.toggleCymbalSelected(); return; }
    if (e.key === 'Escape') { ed.sel.clear(); ed.selBeat = -1; updateSel(); return; }
    if (e.key === 'Home') { e.preventDefault(); player.seek(0); return; }
    if (e.key === 'ArrowUp' || e.key === 'ArrowDown') { e.preventDefault(); player.seek(Math.max(0, ed.stepTime(player.time, e.key === 'ArrowUp' ? 1 : -1, e.shiftKey))); return; }
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); player.seek(Math.max(0, player.time + (e.key === 'ArrowRight' ? 5 : -5))); return; }
    if (/^[1-5]$/.test(e.key) && !ctrl) { e.preventDefault(); ed.startPass(+e.key - 1); return; }
  });

  /* ============================================================ start */
  (async function init() {
    refreshLibrary();
    api('/api/version').catch((e) => { if (e.status) $('#oldCopy').hidden = false; });
    settings = await api('/api/settings').catch(() => ({}));
    $('#gpuLine').textContent = settings.gpu ? `AI runs on ${settings.gpu}` : 'No NVIDIA GPU found: the AI will run on the CPU (slow)';
    segInit('#snapSeg', String(settings.snap ?? 4), (v) => { ed.snapDiv = +v; saveSetting({ snap: v }); }); ed.snapDiv = +(settings.snap ?? 4);
    segInit('#speedSeg', String(settings.speed ?? 1), (v) => { player.setRate(+v); saveSetting({ speed: +v }); }); player.setRate(+(settings.speed ?? 1));
    segInit('#passFrom', 'here', (v) => { ed.opts.passFrom = v; });
    $('#volDrums').value = settings.drums_volume ?? 1; $('#volSong').value = settings.song_volume ?? 0.8; setVol();
    $('#optMetro').checked = !!settings.metronome; ed.opts.metro = !!settings.metronome;
    $('#zoom').value = settings.zoom ?? 1; ed.setZoom(+(settings.zoom ?? 1));
    $('#optPreroll').checked = ed.opts.preroll; $('#optShowOld').checked = ed.opts.showOld; $('#optSnapTaps').checked = ed.opts.snapTaps;
    setTapOff(settings.tap_offset_ms ?? 0);
  })();
})(window);
