import assert from 'node:assert/strict';
import { test } from 'node:test';

import { bandDb, channelDb, passDb } from '../ui/js/eq.js';
import { bwDisplay, bwToQ, delayDisplay, fmtHz, getAt, parseNumber, qToBw, quantize, scrubValue, setAt, stepValue } from '../ui/js/util.js';

const near = (actual, expected, tol = 0.05) => assert.ok(Math.abs(actual - expected) <= tol, `${actual} is not ${expected} ± ${tol}`);
const band = (kind, freq_hz, gain_db = 0, q = 1) => ({ enabled: true, kind, freq_hz, gain_db, q });
const pass = (kind, freq_hz) => ({ enabled: true, kind, freq_hz });
const GAIN = { min: -48, max: 12, step: 0.1, default: 0, unit: 'dB', decimals: 2 };
const HZ = { min: 20, max: 20000, step: 1, default: 1000, unit: 'Hz', decimals: 0 };

test('a bell reaches its gain at f0 and is flat far away', () => {
  near(bandDb(band('Bell', 1000, 6), 1000), 6);
  near(bandDb(band('Bell', 1000, -9, 4), 1000), -9);
  near(bandDb(band('Bell', 1000, 6), 20), 0, 0.1);
});

test('shelves reach their gain on their side and half of it at f0', () => {
  near(bandDb(band('Low Shelf', 200, 6, 0.7), 20), 6, 0.1);
  near(bandDb(band('Low Shelf', 200, 6, 0.7), 200), 3);
  near(bandDb(band('Low Shelf', 200, 6, 0.7), 20000), 0);
  near(bandDb(band('High Shelf', 2000, -6, 0.7), 20000), -6, 0.1);
});

test('notch, pass and all-pass bands have the expected shape', () => {
  assert.ok(bandDb(band('Notch', 1000, 0, 2), 1000) < -100);
  near(bandDb(band('Band Pass', 1000, 0, 2), 1000), 0);
  near(bandDb(band('High Pass', 1000, 0, 0.7071), 1000), -3.01);
  near(bandDb(band('AllPass', 1000, 0, 2), 700), 0, 0);
  near(bandDb({ ...band('Bell', 1000, 6), enabled: false }, 1000), 0, 0);
});

test('pass filters: corner level and slope per family', () => {
  near(passDb(pass('Butterworth 24 dB', 100), 100, true), -3.01);
  near(passDb(pass('Butterworth 24 dB', 100), 50, true), -24.08);
  near(passDb(pass('Linkwitz-Riley 24 dB', 100), 100, true), -6.02);
  near(passDb(pass('Linkwitz-Riley 24 dB', 100), 25, true), -48.2);
  near(passDb(pass('Bessel 12 dB', 1000), 1000, false), -3.01, 0.02);
  near(passDb(pass('Bessel 24 dB', 1000), 1000, false), -3.01, 0.02);
  near(passDb(pass('Linkwitz-Riley 24 dB', 100), 50, true), passDb(pass('Linkwitz-Riley 24 dB', 100), 200, false), 1e-9);
});

test('a channel response sums its filters', () => {
  const ch = {
    hpf: pass('Linkwitz-Riley 24 dB', 100),
    lpf: { ...pass('Butterworth 12 dB', 5000), enabled: false },
    peq: [band('Bell', 1000, 6), band('Bell', 1000, -2)],
  };
  near(channelDb(ch, 1000), 4 + passDb(ch.hpf, 1000, true));
});

test('quantize clamps and rounds like the Rust catalog', () => {
  assert.equal(quantize(30, GAIN), 12);
  assert.equal(quantize(-11.154, GAIN), -11.15);
  assert.equal(quantize(Number.NaN, GAIN), 0);
  assert.equal(quantize(parseNumber(fmtHz(1234), HZ), HZ), 1234);
});

test('typed values are read with their units', () => {
  assert.equal(parseNumber('-6', GAIN), -6);
  assert.equal(parseNumber('−3.5 dB', GAIN), -3.5);
  assert.equal(parseNumber('1,5', GAIN), 1.5);
  assert.equal(parseNumber('1.2k', HZ), 1200);
  assert.equal(parseNumber('1.2k', GAIN), 1.2);
  assert.ok(Number.isNaN(parseNumber('loud', GAIN)));
});

test('frequencies show in Hz or kHz without losing whole hertz', () => {
  assert.equal(fmtHz(80), '80 Hz');
  assert.equal(fmtHz(1234), '1.234 kHz');
  assert.equal(fmtHz(1250), '1.25 kHz');
  assert.equal(fmtHz(20000), '20 kHz');
});

test('steps are linear, except frequencies which move in octaves', () => {
  near(stepValue(1000, 12, HZ), 2000, 1e-9);
  near(stepValue(-6, 3, GAIN), -5.7, 1e-9);
  near(scrubValue(20, 1, HZ), 20000, 1e-6);
  near(scrubValue(0, 0.5, GAIN), 30, 1e-9);
});

test('JSON pointers read and write nested values', () => {
  const doc = { program: { outputs: [{ peq: [{ gain_db: 0 }] }] } };
  setAt(doc, '/program/outputs/0/peq/0/gain_db', -3);
  assert.equal(getAt(doc, '/program/outputs/0/peq/0/gain_db'), -3);
  assert.equal(getAt(doc, '/program/inputs/9/name'), undefined);
});

test('delays show in ms, m or ft and read any of them back', () => {
  assert.equal(delayDisplay('ms').format(5), '5.00 ms');
  assert.equal(delayDisplay('m').format(10), '3.430 m');
  assert.equal(delayDisplay('ft').format(10), '11.25 ft');
  near(delayDisplay('ms').parse('3.43 m'), 10, 1e-9);
  near(delayDisplay('m').parse('3,43'), 10, 1e-9);
  near(delayDisplay('m').parse('2 ms'), 2, 1e-9);
  assert.ok(Number.isNaN(delayDisplay('ms').parse('far')));
});

test('Q and bandwidth convert both ways', () => {
  near(qToBw(1.4142), 1, 1e-3);
  near(qToBw(0.6667), 2, 1e-3);
  near(bwToQ(qToBw(3)), 3, 1e-9);
  assert.equal(bwDisplay.format(1.4142), '1.00 oct');
  near(bwDisplay.parse('1 oct'), 1.4142, 1e-3);
  assert.ok(Number.isNaN(bwDisplay.parse('0')));
});
