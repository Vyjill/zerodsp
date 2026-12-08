/** Canvas frequency-response graphs: the large interactive one and the small strip thumbnails. */
import { h } from './dom.js';
import { F_MAX, F_MIN } from './eq.js';
import { clamp, fmtHz } from './util.js';

const PAD = { l: 38, r: 14, t: 12, b: 22 };
const MAJOR_F = [20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000];
const MINOR_F = [10, 100, 1000, 10000]
  .flatMap(decade => [2, 3, 4, 5, 6, 7, 8, 9].map(m => decade * m))
  .filter(f => f > F_MIN && f < F_MAX && !MAJOR_F.includes(f));
const THEME = { bg: '#14171b', grid: '#20252c', major: '#2c333c', zero: '#4a535f', text: '#7d8794', readout: '#e3e7ec' };
const HIT_PX = 14;
const WHEEL_HIT_PX = 24;
/** Drag speed while Shift is held. */
const FINE = 0.2;

const line = (g, x0, y0, x1, y1) => {
  g.beginPath();
  g.moveTo(x0, y0);
  g.lineTo(x1, y1);
  g.stroke();
};

const fmtDb = db => `${db > 0 ? '+' : ''}${db.toFixed(1)} dB`.replace('-', '−');

/**
 * Frequency-response graph: log frequency on x from 20 Hz to 20 kHz, dB on y from `dbMin` to `dbMax`.
 *
 * `curves()` returns `{ db, color, width, fill, dash }` items, `db` sampled at `freqs`.
 * If `fill` is set, the area between the curve and 0 dB is painted with it.
 *
 * `handles()` returns draggable points `{ key, f, db, color, label, hollow, selected, fixedY, info,
 * select(), drag(f, db, event), wheel(dir, event), reset() }`; only `key`, `f` and `db` are required.
 * Dragging moves a handle, along x only if `fixedY`; Shift makes it fine. The wheel calls `wheel(±1)`,
 * a double-click calls `reset()`. `info` is shown while the handle is hovered or dragged.
 *
 * Both lists are read again on every `redraw()`. Returns `{ el, redraw }`.
 */
export function freqGraph({ dbMin, dbMax, freqs, curves, handles = () => [], height = 260 }) {
  const canvas = h('canvas');
  const el = h('div', { class: 'graph', style: { height: `${height}px` } }, canvas);
  let w = 0;
  let ht = 0;
  let list = [];
  let hover = null;
  let drag = null;
  let cursor = null;

  const plotW = () => w - PAD.l - PAD.r;
  const plotH = () => ht - PAD.t - PAD.b;
  const xOf = f => PAD.l + (Math.log(f / F_MIN) / Math.log(F_MAX / F_MIN)) * plotW();
  const fOf = x => F_MIN * (F_MAX / F_MIN) ** ((x - PAD.l) / plotW());
  const yOf = db => PAD.t + ((dbMax - db) / (dbMax - dbMin)) * plotH();
  const dbOf = y => dbMax - ((y - PAD.t) / plotH()) * (dbMax - dbMin);
  const yHandle = hd => yOf(clamp(hd.db, dbMin, dbMax));
  const inPlot = p => p.x >= PAD.l && p.x <= PAD.l + plotW() && p.y >= PAD.t && p.y <= PAD.t + plotH();
  const find = key => list.find(hd => hd.key === key);
  const local = e => {
    const r = canvas.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  };

  /** Returns the handle nearest to point `p` within `radius` pixels, or null. Ties go to the one drawn on top. */
  function hit(p, radius = HIT_PX) {
    let best = null;
    let bestD = radius;
    for (const hd of list) {
      const d = Math.hypot(xOf(hd.f) - p.x, yHandle(hd) - p.y);
      if (d <= bestD) [best, bestD] = [hd, d];
    }
    return best;
  }

  function drawGrid(g) {
    g.lineWidth = 1;
    g.font = '10px system-ui, sans-serif';
    g.fillStyle = THEME.text;
    g.textAlign = 'center';
    g.textBaseline = 'top';
    for (const f of [...MINOR_F, ...MAJOR_F]) {
      const major = MAJOR_F.includes(f);
      const x = Math.round(xOf(f)) + 0.5;
      g.strokeStyle = major ? THEME.major : THEME.grid;
      line(g, x, PAD.t, x, PAD.t + plotH());
      if (major) g.fillText(f >= 1000 ? `${f / 1000}k` : String(f), x, PAD.t + plotH() + 6);
    }
    g.textAlign = 'right';
    g.textBaseline = 'middle';
    const step = dbMax - dbMin > 48 ? 12 : 6;
    for (let db = Math.ceil(dbMin / step) * step; db <= dbMax; db += step) {
      const y = Math.round(yOf(db)) + 0.5;
      g.strokeStyle = db === 0 ? THEME.zero : THEME.major;
      line(g, PAD.l, y, PAD.l + plotW(), y);
      g.fillText(db > 0 ? `+${db}` : String(db).replace('-', '−'), PAD.l - 6, y);
    }
  }

  function drawCurve(g, { db, color, width = 1.5, fill, dash }) {
    const path = new Path2D();
    freqs.forEach((f, i) => {
      const x = xOf(f);
      const y = yOf(clamp(db[i], dbMin - 20, dbMax + 20));
      if (i) path.lineTo(x, y);
      else path.moveTo(x, y);
    });
    if (fill) {
      const area = new Path2D(path);
      area.lineTo(xOf(freqs.at(-1)), yOf(0));
      area.lineTo(xOf(freqs[0]), yOf(0));
      area.closePath();
      g.fillStyle = fill;
      g.fill(area);
    }
    g.setLineDash(dash ?? []);
    g.strokeStyle = color;
    g.lineWidth = width;
    g.stroke(path);
    g.setLineDash([]);
  }

  function drawHandle(g, hd) {
    const active = hd.key === drag?.key || hd.key === hover;
    const r = (hd.label?.length > 1 ? 10 : 8) + (active || hd.selected ? 2 : 0);
    const x = xOf(hd.f);
    const y = yHandle(hd);
    g.beginPath();
    g.arc(x, y, r, 0, 2 * Math.PI);
    g.fillStyle = hd.hollow ? THEME.bg : hd.color;
    g.fill();
    g.lineWidth = hd.selected ? 2.5 : 1.5;
    g.strokeStyle = hd.selected ? '#ffffff' : hd.color;
    g.stroke();
    if (!hd.label) return;
    g.fillStyle = hd.hollow ? hd.color : '#101216';
    g.font = '600 10px system-ui, sans-serif';
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.fillText(hd.label, x, y + 0.5);
  }

  function drawReadout(g) {
    const key = drag?.key ?? hover;
    let text = key != null ? find(key)?.info : null;
    if (!text && cursor && inPlot(cursor)) text = `${fmtHz(fOf(cursor.x))}   ${fmtDb(dbOf(cursor.y))}`;
    if (!text) return;
    g.font = '12px system-ui, sans-serif';
    const tw = g.measureText(text).width;
    const x = PAD.l + plotW() - tw - 18;
    const y = PAD.t + 6;
    g.fillStyle = 'rgba(14, 16, 19, 0.88)';
    g.fillRect(x, y, tw + 12, 22);
    g.fillStyle = THEME.readout;
    g.textAlign = 'left';
    g.textBaseline = 'middle';
    g.fillText(text, x + 6, y + 11);
  }

  function redraw() {
    list = handles();
    const g = canvas.getContext('2d');
    if (!g || !w) return;
    const dpr = window.devicePixelRatio || 1;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.fillStyle = THEME.bg;
    g.fillRect(0, 0, w, ht);
    drawGrid(g);
    g.save();
    g.beginPath();
    g.rect(PAD.l, PAD.t, plotW(), plotH());
    g.clip();
    for (const c of curves()) drawCurve(g, c);
    g.restore();
    for (const hd of list) drawHandle(g, hd);
    drawReadout(g);
  }

  function resize() {
    w = el.clientWidth;
    ht = el.clientHeight;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(ht * dpr);
    canvas.style.width = `${w}px`;
    canvas.style.height = `${ht}px`;
    redraw();
  }

  canvas.addEventListener('pointerdown', e => {
    const p = local(e);
    const hd = e.button === 0 && hit(p);
    if (!hd) return;
    e.preventDefault();
    canvas.setPointerCapture(e.pointerId);
    drag = { key: hd.key, x: xOf(hd.f), y: yHandle(hd), last: p };
    canvas.style.cursor = 'grabbing';
    hd.select?.();
  });
  canvas.addEventListener('pointermove', e => {
    const p = local(e);
    cursor = p;
    if (drag) {
      const hd = find(drag.key);
      const k = e.shiftKey ? FINE : 1;
      drag.x = clamp(drag.x + (p.x - drag.last.x) * k, PAD.l, PAD.l + plotW());
      if (!hd?.fixedY) drag.y = clamp(drag.y + (p.y - drag.last.y) * k, PAD.t, PAD.t + plotH());
      drag.last = p;
      hd?.drag?.(fOf(drag.x), dbOf(drag.y), e);
    } else {
      hover = hit(p)?.key ?? null;
      canvas.style.cursor = hover != null ? 'grab' : 'crosshair';
    }
    redraw();
  });
  const endDrag = () => {
    if (!drag) return;
    drag = null;
    canvas.style.cursor = 'grab';
    redraw();
  };
  canvas.addEventListener('pointerup', endDrag);
  canvas.addEventListener('pointercancel', endDrag);
  canvas.addEventListener('pointerleave', () => {
    if (drag) return;
    cursor = null;
    hover = null;
    redraw();
  });
  canvas.addEventListener('wheel', e => {
    const hd = hit(local(e), WHEEL_HIT_PX);
    if (!hd?.wheel) return;
    e.preventDefault();
    hd.wheel(-Math.sign(e.deltaY || e.deltaX), e);
  }, { passive: false });
  canvas.addEventListener('dblclick', e => hit(local(e))?.reset?.());

  if (window.ResizeObserver) new ResizeObserver(resize).observe(el);
  return { el, redraw };
}

/**
 * Draws `db`, sampled on a log frequency axis, onto the small `canvas` from `dbMin` to `dbMax`.
 * The canvas is drawn at its attribute size; CSS may shrink it for sharp lines on HiDPI screens.
 */
export function sparkline(canvas, db, { dbMin = -24, dbMax = 18, color = '#4da3ff' } = {}) {
  const g = canvas.getContext('2d');
  if (!g) return;
  const { width: w, height: ht } = canvas;
  const y = v => ((dbMax - clamp(v, dbMin, dbMax)) / (dbMax - dbMin)) * ht;
  g.clearRect(0, 0, w, ht);
  g.lineWidth = 1;
  g.strokeStyle = THEME.zero;
  line(g, 0, Math.round(y(0)) + 0.5, w, Math.round(y(0)) + 0.5);
  g.beginPath();
  db.forEach((v, i) => {
    const x = (i / (db.length - 1)) * w;
    if (i) g.lineTo(x, y(v));
    else g.moveTo(x, y(v));
  });
  g.strokeStyle = color;
  g.lineWidth = 2;
  g.stroke();
}
