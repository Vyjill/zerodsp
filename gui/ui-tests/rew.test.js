import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { hasGain } from '../ui/js/eq.js';
import { parseRew, peqFromRew, peqToRew } from '../ui/js/rew.js';

const { catalog } = JSON.parse(readFileSync(new URL('../ui/mock/session.json', import.meta.url), 'utf8'));
const DEFAULTS = catalog.peq_default;
const fromRew = text => peqFromRew(parseRew(text), DEFAULTS, catalog.ranges);

const HEADER = 'Number\tEnabled\tControl\tType\tFrequency(Hz)\tGain(dB)\tQ\tBandwidth(Hz)\tTargetT60(ms)\tShape\tSlope_dB/oct\tFrequency2(Hz)\t_Q2_\tSlope2_dB/oct\t';
const NONE = n => `${n}\tTrue\tAuto\tNone\t`;
/** A table as REW copies it: two room-mode cuts, 18 unused filters, two unused compound filters. */
const SAMPLE = [
  'Generic',
  HEADER,
  '1\tTrue\tAuto\tPK\t59.50\t-8.10\t2.786\t21.36\t',
  '2\tTrue\tAuto\tPK\t89.30\t-4.80\t3.325\t26.86\t',
  ...Array.from({ length: 18 }, (_, i) => NONE(i + 3)),
  'Compound_filters',
  NONE(1),
  NONE(2),
].join('\r\n');

test('a REW table gives its filters other than None', () => {
  assert.deepEqual(parseRew(SAMPLE), [
    { number: 1, enabled: true, type: 'PK', freq_hz: 59.5, gain_db: -8.1, q: 2.786 },
    { number: 2, enabled: true, type: 'PK', freq_hz: 89.3, gain_db: -4.8, q: 3.325 },
  ]);
});

test('a paste whose tabs became spaces, or without its header, reads the same', () => {
  assert.deepEqual(parseRew(SAMPLE.replaceAll('\t', '    ')), parseRew(SAMPLE));
  assert.deepEqual(parseRew('1\tFalse\tAuto\tPK\t59,5\t-8,1\t2,786'), [
    { number: 1, enabled: false, type: 'PK', freq_hz: 59.5, gain_db: -8.1, q: 2.786 },
  ]);
});

test('filters fill bands from 1, rounded to the PEQ resolution; other bands are the defaults', () => {
  const { peq, count, clamped } = fromRew(SAMPLE);
  assert.equal(count, 2);
  assert.deepEqual(clamped, []);
  assert.deepEqual(peq[0], { enabled: true, kind: 'Bell', freq_hz: 60, q: 2.8, gain_db: -8.1 });
  assert.deepEqual(peq[1], { enabled: true, kind: 'Bell', freq_hz: 89, q: 3.3, gain_db: -4.8 });
  assert.deepEqual(peq.slice(2), DEFAULTS.slice(2));
});

test('types map to PEQ kinds; a Butterworth pass needs no Q', () => {
  const kinds = fromRew('1\tTrue\tAuto\tHP\t30\t\t\n2\tTrue\tAuto\tLSC\t100\t4\t0.7\n3\tTrue\tAuto\tNO\t1000\t0\t10').peq.slice(0, 3);
  assert.deepEqual(kinds.map(b => [b.kind, b.q, b.gain_db]), [['High Pass', 0.7, 0], ['Low Shelf', 0.7, 4], ['Notch', 10, 0]]);
});

test('values outside the PEQ range are clamped and reported', () => {
  const { peq, clamped } = fromRew('1\tTrue\tAuto\tPK\t15\t-25\t2');
  assert.deepEqual([peq[0].freq_hz, peq[0].gain_db], [20, -18]);
  assert.deepEqual(clamped, ['filter 1 frequency', 'filter 1 gain']);
});

test('what the PEQ cannot hold is refused', () => {
  const rows = n => Array.from({ length: n }, (_, i) => `${i + 1}\tTrue\tAuto\tPK\t100\t-3\t1`).join('\n');
  assert.throws(() => fromRew(rows(11)), /11 filters; the PEQ has 10 bands/);
  assert.throws(() => fromRew('1\tTrue\tAuto\tLS\t100\t3'), /type LS has no PEQ equivalent/);
  assert.throws(() => fromRew('1\tTrue\tAuto\tPK\t100\t-3'), /has no Q/);
  assert.throws(() => parseRew(`${SAMPLE}\n3\tTrue\tAuto\tLT\t30\t0\t0.7`), /compound filter 3/);
  assert.throws(() => parseRew('Kick drum, 60 Hz'), /No REW filter table/);
});

test('a PEQ written as a REW table reads back unchanged', () => {
  const kinds = catalog.peq_types;
  const peq = DEFAULTS.map((band, i) => ({ ...band, kind: kinds[i % kinds.length], enabled: i !== 3, gain_db: i - 4.5, q: (7 + 10 * i) / 10 }));
  const text = peqToRew(peq);
  assert.match(text, /^Generic\nNumber\tEnabled/);
  assert.match(text, /\n1\tTrue\tManual\tPK\t20\.00\t-4\.50\t0\.700\t28\.57\t\n/);
  const back = fromRew(text).peq;
  assert.deepEqual(back, peq.map((band, i) => (hasGain(band.kind) ? band : { ...band, gain_db: DEFAULTS[i].gain_db })));
});
