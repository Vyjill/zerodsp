/**
 * PEQ to and from REW (Room EQ Wizard) filter tables.
 *
 * The table is the text REW gives for an equaliser: its name ("Generic"), a header row, one row
 * per filter, then a "Compound_filters" section. Columns are tab-separated and found by their
 * header name, so a table without its header is read with REW's column order.
 */
import { hasGain } from './eq.js';
import { quantize } from './util.js';

const COLUMNS = [
  'Number', 'Enabled', 'Control', 'Type', 'Frequency(Hz)', 'Gain(dB)', 'Q', 'Bandwidth(Hz)',
  'TargetT60(ms)', 'Shape', 'Slope_dB/oct', 'Frequency2(Hz)', '_Q2_', 'Slope2_dB/oct',
];

/**
 * REW filter type → [PEQ kind, Q to use when the row has none]. A null Q means the row must give one.
 * Shelves need a Q: REW's LS and HS use a corner frequency, the PEQ shelf a mid-point one.
 */
const FROM_REW = {
  PK: ['Bell', null],
  MODAL: ['Bell', null],
  LSC: ['Low Shelf', null],
  HSC: ['High Shelf', null],
  NO: ['Notch', null],
  AP: ['AllPass', null],
  BP: ['Band Pass', null],
  HP: ['High Pass', Math.SQRT1_2],
  HPQ: ['High Pass', null],
  LP: ['Low Pass', Math.SQRT1_2],
  LPQ: ['Low Pass', null],
};

/** PEQ kind → the REW type written on export. Each reads back through FROM_REW to the same kind. */
const TO_REW = {
  Bell: 'PK', 'Low Shelf': 'LSC', 'High Shelf': 'HSC', Notch: 'NO',
  AllPass: 'AP', 'Band Pass': 'BP', 'High Pass': 'HPQ', 'Low Pass': 'LPQ',
};

const fail = message => {
  throw new Error(message);
};

/** Splits `line` into cells. A paste may have turned REW's tabs into runs of spaces. */
const cellsOf = line => (line.includes('\t') ? line.split('\t') : line.split(/\s+/)).map(c => c.trim());

/** Returns the number in `cell`, read with a dot or a comma. If `cell` is empty or not a number, returns undefined. */
function numberOf(cell) {
  if (!cell) return undefined;
  const n = Number(cell.replace(',', '.'));
  return Number.isFinite(n) ? n : undefined;
}

/**
 * Reads the REW filter table `text`. Returns the equaliser's filters other than "None", in table order,
 * as `{ number, enabled, type, freq_hz, gain_db, q }`; a value missing from the row is undefined.
 * Throws if `text` has no filter row, or if a compound filter is set: the PEQ has no equivalent.
 */
export function parseRew(text) {
  let columns = COLUMNS;
  let compound = false;
  let rows = 0;
  const filters = [];
  for (const line of String(text).split(/\r?\n/)) {
    const cells = cellsOf(line.trim());
    const [first] = cells;
    if (!first) continue;
    if (first.toLowerCase() === 'number') {
      columns = cells;
    } else if (!/^\d+$/.test(first)) {
      compound = /^compound/i.test(first);
    } else {
      rows++;
      const cell = name => cells[columns.indexOf(name)];
      const type = cell('Type') ?? 'None';
      if (type.toLowerCase() === 'none') continue;
      if (compound) fail(`REW compound filter ${first} (${type}) has no PEQ equivalent.`);
      filters.push({
        number: Number(first),
        enabled: !/^(false|off|0)$/i.test(cell('Enabled') ?? ''),
        type,
        freq_hz: numberOf(cell('Frequency(Hz)')),
        gain_db: numberOf(cell('Gain(dB)')),
        q: numberOf(cell('Q')),
      });
    }
  }
  if (!rows) fail('No REW filter table found: expected rows such as “1  True  Auto  PK  59.50  -8.10  2.786”.');
  return filters;
}

/**
 * Returns the PEQ that applies REW `filters` (from `parseRew`): filter n goes to band n, and the
 * other bands are the ones of `defaults`. Values are clamped and rounded to `ranges` (the catalog's).
 * Returns `{ peq, count, clamped }`; `clamped` names each value that lay outside its range.
 * Throws if there are more filters than bands, or if a filter has no PEQ equivalent or lacks a value.
 */
export function peqFromRew(filters, defaults, ranges) {
  if (filters.length > defaults.length) {
    fail(`REW lists ${filters.length} filters; the PEQ has ${defaults.length} bands.`);
  }
  const clamped = [];
  const peq = defaults.map((band, i) => {
    const f = filters[i];
    if (!f) return { ...band };
    const fit = (value, key, label) => {
      const range = ranges[key];
      if (value < range.min || value > range.max) clamped.push(`filter ${f.number} ${label}`);
      return quantize(value, range);
    };
    const [kind, fixedQ] = FROM_REW[f.type.toUpperCase()] ?? fail(`REW filter ${f.number}: type ${f.type} has no PEQ equivalent.`);
    const need = (value, what) => value ?? fail(`REW filter ${f.number} (${f.type}) has no ${what}.`);
    return {
      enabled: f.enabled,
      kind,
      freq_hz: fit(need(f.freq_hz, 'frequency'), 'peq.freq_hz', 'frequency'),
      q: fit(need(f.q ?? fixedQ, 'Q'), 'peq.q', 'Q'),
      gain_db: hasGain(kind) ? fit(need(f.gain_db, 'gain'), 'peq.gain_db', 'gain') : band.gain_db,
    };
  });
  return { peq, count: filters.length, clamped };
}

/** Returns PEQ `peq` as a REW filter table, one row per band. `parseRew` and `peqFromRew` read it back unchanged. */
export function peqToRew(peq) {
  const rows = peq.map((band, i) => {
    const type = TO_REW[band.kind];
    const gain = hasGain(band.kind) ? band.gain_db : 0;
    const cells = [i + 1, band.enabled ? 'True' : 'False', 'Manual', type, band.freq_hz.toFixed(2), gain.toFixed(2), band.q.toFixed(3)];
    if (type === 'PK') cells.push((band.freq_hz / band.q).toFixed(2));
    return cells;
  });
  const lines = ['Generic', COLUMNS, ...rows, 'Compound_filters', [1, 'True', 'Auto', 'None'], [2, 'True', 'Auto', 'None']];
  return lines.map(line => (Array.isArray(line) ? `${line.join('\t')}\t` : line)).join('\n') + '\n';
}
