/**
 * Magnitude responses of the channel filters, for drawing only.
 *
 * Analog prototypes: the curves need no sample rate and do not cramp near Nyquist.
 * The unit's own filter shapes are unknown; these are the textbook RBJ, Butterworth,
 * Linkwitz-Riley and Bessel responses.
 */

export const F_MIN = 20;
export const F_MAX = 20000;
const FLOOR_DB = -120;

const GAIN_TYPES = new Set(['Bell', 'Low Shelf', 'High Shelf']);

/** Bessel low-pass denominators (highest power first) and the frequency where each is 3 dB down. */
const BESSEL = {
  2: { poly: [1, 3, 3], w3: 1.3617 },
  4: { poly: [1, 10, 45, 105, 105], w3: 2.1139 },
};

/** Returns true if PEQ filter type `kind` has a gain parameter. */
export const hasGain = kind => GAIN_TYPES.has(kind);

/** Returns `n` frequencies evenly spaced on a log scale from F_MIN to F_MAX. */
export const logFreqs = (n = 240) => Array.from({ length: n }, (_, i) => F_MIN * (F_MAX / F_MIN) ** (i / (n - 1)));

/** Returns 20·log10|N(jw) / D(jw)| for second-order polynomials given as [s², s, 1] coefficients. */
function biquadDb([n2, n1, n0], [d2, d1, d0], w) {
  const num = (n0 - n2 * w * w) ** 2 + (n1 * w) ** 2;
  const den = (d0 - d2 * w * w) ** 2 + (d1 * w) ** 2;
  return Math.max(FLOOR_DB, 10 * Math.log10(num / den));
}

/** Returns 20·log10|c0 / P(jw)| for polynomial `poly`, highest power first, c0 its last coefficient. */
function allPoleDb(poly, w) {
  let re = 0;
  let im = 0;
  for (const c of poly) [re, im] = [c - im * w, re * w];
  const c0 = poly.at(-1);
  return Math.max(FLOOR_DB, 10 * Math.log10((c0 * c0) / (re * re + im * im)));
}

/** Returns the gain in dB of PEQ `band` at `f` Hz. If the band is off, returns 0. */
export function bandDb(band, f) {
  if (!band.enabled) return 0;
  const w = f / band.freq_hz;
  const q = band.q;
  const a = 10 ** (band.gain_db / 40);
  const k = Math.sqrt(a) / q;
  switch (band.kind) {
    case 'Bell': return biquadDb([1, a / q, 1], [1, 1 / (a * q), 1], w);
    case 'Low Shelf': return biquadDb([a, a * k, a * a], [a, k, 1], w);
    case 'High Shelf': return biquadDb([a * a, a * k, a], [1, k, a], w);
    case 'Notch': return biquadDb([1, 0, 1], [1, 1 / q, 1], w);
    case 'Band Pass': return biquadDb([0, 1 / q, 0], [1, 1 / q, 1], w);
    case 'High Pass': return biquadDb([1, 0, 0], [1, 1 / q, 1], w);
    case 'Low Pass': return biquadDb([0, 0, 1], [1, 1 / q, 1], w);
    default: return 0; // AllPass: flat magnitude.
  }
}

/**
 * Returns the gain in dB at `f` Hz of the pass filter `filter` (an HPF or LPF block).
 * If `high`, it is a high-pass, else a low-pass. If the filter is off, returns 0.
 * The slope in the kind name sets the order: 6 dB per order.
 */
export function passDb(filter, f, high) {
  if (!filter.enabled) return 0;
  const x = high ? filter.freq_hz / f : f / filter.freq_hz;
  const [, family = 'Butterworth', slope = '12'] = /^(.+) (\d+) dB$/.exec(filter.kind) ?? [];
  const order = Number(slope) / 6;
  if (family === 'Linkwitz-Riley') return Math.max(FLOOR_DB, -20 * Math.log10(1 + x ** order));
  const bessel = family === 'Bessel' && BESSEL[order];
  if (bessel) return allPoleDb(bessel.poly, x * bessel.w3);
  return Math.max(FLOOR_DB, -10 * Math.log10(1 + x ** (2 * order)));
}

/** Returns the EQ gain in dB of channel `ch` at `f` Hz: HPF, LPF and PEQ. Channel gain and dynamics are left out. */
export const channelDb = (ch, f) =>
  passDb(ch.hpf, f, true) + passDb(ch.lpf, f, false) + ch.peq.reduce((sum, band) => sum + bandDb(band, f), 0);

/** Returns `channelDb` of `ch` at each of `freqs`. */
export const responseDb = (ch, freqs) => freqs.map(f => channelDb(ch, f));
