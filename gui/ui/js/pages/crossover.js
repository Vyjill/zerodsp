/** Crossover: all outputs on one graph and one table, to set up a multi-way system in one place. */
import { h, icon } from '../dom.js';
import { channelDb, logFreqs, passDb } from '../eq.js';
import { freqGraph } from '../graph.js';
import { channelLabel, DELAY_UNIT_NAMES, fmtHz, linkPointer, quantize } from '../util.js';
import { card, delay, num, preference, select, toggle } from '../widgets.js';

const FREQS = logFreqs(240);
const IDX = [0, 1, 2, 3];
const HUES = [210, 28, 145, 285];
const color = (o, alpha = 1) => `hsla(${HUES[o]}, 80%, 62%, ${alpha})`;
const shortPass = kind => kind.replace('Linkwitz-Riley', 'LR').replace('Butterworth', 'BW').replace(' dB', '');

export default function crossover(ctx) {
  ctx.ui.xoverFull ??= true;
  /** Returns the level of output `ch` at `f`: filters only, or with PEQ and channel gain. */
  const level = (ch, f) => (ctx.ui.xoverFull ? channelDb(ch, f) + ch.gain_db : passDb(ch.hpf, f, true) + passDb(ch.lpf, f, false));
  const outputs = () => ctx.value('/program/outputs');

  const graph = freqGraph({
    dbMin: -48,
    dbMax: 12,
    freqs: FREQS,
    height: 300,
    curves: () => outputs().map((ch, o) => ({
      db: FREQS.map(f => level(ch, f)),
      color: color(o, ch.mute ? 0.35 : 1),
      width: 2,
      dash: ch.mute ? [5, 4] : null,
    })),
    handles: () => outputs().flatMap((ch, o) => ['hpf', 'lpf'].filter(key => ch[key].enabled).map(key => ({
      key: `${o}${key}`,
      f: ch[key].freq_hz,
      db: level(ch, ch[key].freq_hz),
      fixedY: true,
      color: color(o),
      label: `${key[0].toUpperCase()}${o + 1}`,
      info: `${channelLabel('outputs', o)} ${key.toUpperCase()} · ${ch[key].kind} · ${fmtHz(ch[key].freq_hz)}`,
      drag: f => ctx.set(`/program/outputs/${o}/${key}/freq_hz`, quantize(f, ctx.range(`${key}.freq_hz`))),
    }))),
  });
  ctx.on(graph.redraw);

  const mode = h('button', { class: 'tog', type: 'button', title: 'Show only the HPF and LPF, or the full output response' }, 'With PEQ and gain');
  mode.addEventListener('click', () => {
    ctx.ui.xoverFull = !ctx.ui.xoverFull;
    ctx.refresh();
  });
  ctx.on(() => mode.setAttribute('aria-pressed', String(ctx.ui.xoverFull)));

  const headings = ['Output', 'Mute', 'Ø', 'Gain', 'Delay', 'HPF', 'Type', 'Freq', 'LPF', 'Type', 'Freq'];
  return h('div', { class: 'crossover' },
    card('Outputs', { actions: [h('span', { class: 'hint' }, 'Drag H/L points to move a crossover'), mode, preference(ctx, 'delayUnit', DELAY_UNIT_NAMES, { title: 'Delay unit' })] },
      graph.el,
      h('div', { class: 'xo-table' },
        h('div', { class: 'xo-row xo-head' }, headings.map(t => h('span', {}, t))),
        IDX.map(o => row(ctx, o)))));
}

function row(ctx, o) {
  const base = `/program/outputs/${o}`;
  const label = h('span');
  const chain = icon('link', 12);
  const name = h('button', { class: 'xo-name', type: 'button', style: { '--c': color(o) }, onclick: () => ctx.go('channel', { bus: 'outputs', index: o }) },
    label, chain);
  ctx.on(() => {
    label.textContent = `${channelLabel('outputs', o)} · ${ctx.value(`${base}/name`)}`;
    chain.style.visibility = ctx.value(linkPointer('outputs', o)) ? 'visible' : 'hidden';
  });
  const pass = key => [
    toggle(ctx, `${base}/${key}/enabled`, 'On'),
    select(ctx, `${base}/${key}/kind`, ctx.catalog.pass_kinds, { format: shortPass }),
    num(ctx, `${base}/${key}/freq_hz`, `${key}.freq_hz`),
  ];
  return h('div', { class: 'xo-row' },
    name,
    toggle(ctx, `${base}/mute`, 'Mute', { variant: 'mute' }),
    toggle(ctx, `${base}/polarity_inverted`, 'Ø', { variant: 'warn', title: 'Invert polarity' }),
    num(ctx, `${base}/gain_db`, 'channel.gain_db', { sign: true }),
    delay(ctx, `${base}/delay_ms`),
    pass('hpf'),
    pass('lpf'));
}
