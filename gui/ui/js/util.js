/** Small pure helpers shared by widgets and pages. */

export const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

/** Returns the value at JSON pointer `pointer` (e.g. `/program/inputs/0/gain_db`) inside `obj`. */
export function getAt(obj, pointer) {
  return pointer.split('/').slice(1).reduce((o, key) => o?.[key], obj);
}

/** Writes `value` at JSON pointer `pointer` inside `obj`. The parent must exist. */
export function setAt(obj, pointer, value) {
  const keys = pointer.split('/').slice(1);
  const last = keys.pop();
  keys.reduce((o, key) => o[key], obj)[last] = value;
}

/** Clamps `v` into `range` and rounds it to `range.decimals`, like the Rust side does. NaN gives the default. */
export function quantize(v, range) {
  if (Number.isNaN(v)) return range.default;
  const scale = 10 ** range.decimals;
  return Math.round(clamp(v, range.min, range.max) * scale) / scale;
}

/** Formats a frequency: "80 Hz", "1.234 kHz", "12.5 kHz". Whole hertz stay exact. */
export function fmtHz(v) {
  if (v < 1000) return `${Math.round(v)} Hz`;
  return `${(v / 1000).toFixed(3).replace(/\.?0+$/, '')} kHz`;
}

/** Returns `v` moved by `steps` wheel or arrow steps of `range`. Frequencies move 1/12 octave per step. */
export function stepValue(v, steps, range) {
  return range.unit === 'Hz' ? v * 2 ** (steps / 12) : v + steps * range.step;
}

/** Returns `v0` moved by `fraction` of the whole of `range`. Frequencies move on a log scale. */
export function scrubValue(v0, fraction, range) {
  return range.unit === 'Hz' ? v0 * (range.max / range.min) ** fraction : v0 + fraction * (range.max - range.min);
}

/** Delay display units, in units per millisecond. Distances assume sound at 343 m/s. */
const DELAY_UNITS = { ms: 1, m: 0.343, ft: 0.343 / 0.3048 };
export const DELAY_UNIT_NAMES = Object.keys(DELAY_UNITS);

/** Returns the distance sound travels in `ms` milliseconds, for the hint under a delay in ms. */
export const delayHint = ms => `≈ ${(ms * DELAY_UNITS.m).toFixed(2)} m`;

/**
 * Returns how a delay field shows and reads values when displayed in `unit` ('ms', 'm' or 'ft').
 * The model keeps milliseconds. Typed text may name another unit: "2.5 m" works in any mode.
 */
export function delayDisplay(unit) {
  return {
    format: ms => `${(ms * DELAY_UNITS[unit]).toFixed(unit === 'm' ? 3 : 2)} ${unit}`,
    parse(text) {
      const m = /^\s*([-+]?\d*[.,]?\d+)\s*(ms|m|ft)?\s*$/i.exec(text);
      return m ? Number(m[1].replace(',', '.')) / DELAY_UNITS[(m[2] ?? unit).toLowerCase()] : NaN;
    },
  };
}

/** Returns the bandwidth in octaves of a band with quality factor `q`. */
export const qToBw = q => (2 / Math.LN2) * Math.asinh(1 / (2 * q));

/** Returns the quality factor of a band `bw` octaves wide. */
export const bwToQ = bw => 1 / (2 * Math.sinh((Math.LN2 / 2) * bw));

/** How a Q field shows and reads values as a bandwidth in octaves. The model keeps Q. */
export const bwDisplay = {
  format: q => `${qToBw(q).toFixed(2)} oct`,
  parse(text) {
    const bw = Number.parseFloat(String(text).replace(',', '.'));
    return bw > 0 ? bwToQ(bw) : NaN;
  },
};

/** Returns "In 2" if the channel still has its default name, else "In 2 · Kick". */
export function fullName(bus, index, name) {
  const label = channelLabel(bus, index);
  return name === label ? label : `${label} · ${name}`;
}

/** Formats `v` with the unit and decimals of `range`. If `sign`, positive values get a "+". */
export function fmtValue(v, range, { sign = false } = {}) {
  if (v == null) return '—';
  if (range.unit === 'Hz') return fmtHz(v);
  const digits = v.toFixed(range.decimals);
  const text = (sign && v > 0 ? '+' : '') + digits.replace('-', '−');
  return range.unit ? `${text} ${range.unit}` : text;
}

/** Parses user input such as "-11", "−3.5 dB", "1.2k" (kHz, frequency fields only). Returns NaN if unreadable. */
export function parseNumber(text, range) {
  const t = String(text).trim().replace(/[−–]/g, '-').replace(',', '.').toLowerCase();
  const m = /^([-+]?\d*\.?\d+)\s*(k)?/.exec(t);
  if (!m) return NaN;
  return Number(m[1]) * (m[2] && range.unit === 'Hz' ? 1000 : 1);
}

/** Returns the GUI label of a channel: "In 1", "Out 4". */
export const channelLabel = (bus, index) => `${bus === 'inputs' ? 'In' : 'Out'} ${index + 1}`;

/** Returns the pointer of the link flag that couples channel `index` of `bus` with its partner. */
export const linkPointer = (bus, index) => `/program/${bus === 'inputs' ? 'input' : 'output'}_links/${index >> 1}`;

/** Returns the message of an error thrown by `invoke` (a string) or by JavaScript. */
export const errorText = err => (typeof err === 'string' ? err : err?.message ?? String(err));
