/**
 * Channel page: every setting of one input or output, on two tabs.
 * General: name, gain, delay, mute, polarity and the EQ you can drag. Advanced: limiter, compressor, mix and FIR.
 */
import { pickFile, saveTextFile } from '../backend.js';
import { h, icon } from '../dom.js';
import { bandDb, hasGain, logFreqs, passDb, responseDb } from '../eq.js';
import { freqGraph } from '../graph.js';
import { parseRew, peqFromRew, peqToRew } from '../rew.js';
import { bwDisplay, channelLabel, clamp, DELAY_UNIT_NAMES, errorText, fmtHz, fullName, linkPointer, quantize } from '../util.js';
import { askPaste, button, card, delay, field, meter, menu, num, preference, select, text, toggle } from '../widgets.js';

const FREQS = logFreqs(240);
const PASS_COLOR = '#c9ced6';
const SHORT_TYPES = { 'Low Shelf': 'Lo Shelf', 'High Shelf': 'Hi Shelf', 'High Pass': 'Hi Pass', 'Low Pass': 'Lo Pass' };
const SECTIONS = [
  ['all', 'Whole channel'], ['peq', 'PEQ'], ['hpf', 'HPF'], ['lpf', 'LPF'],
  ['limiter', 'Limiter'], ['compressor', 'Compressor'], ['sends', 'Routing'], ['fir', 'FIR'],
];

/** Returns the colour of PEQ band `i`, with opacity `alpha`. */
export const bandColor = (i, alpha = 1) => `hsla(${(200 + i * 36) % 360}, 75%, 64%, ${alpha})`;

const shortPass = kind => kind.replace('Linkwitz-Riley', 'LR').replace('Butterworth', 'BW').replace(' dB', '');
const signed = v => `${v > 0 ? '+' : ''}${v.toFixed(1)}`.replace('-', '−');

export const CHANNEL_TABS = [['general', 'General'], ['advanced', 'Advanced']];
const HELD = 'Not sent to the unit: this band’s address was never seen in a capture. Allow unverified frames on the Unit page to send it.';
/** True if the live unit of `view` holds back the frames of the PEQ band at `pointer`. */
const isHeld = (view, pointer) => Boolean(view.link?.held_bands.includes(pointer));

/** Builds the page for the channel and the tab (`ctx.ui.channelTab`) last shown. */
export default function channelPage(ctx) {
  const at = { ...ctx.ui.channel };
  const base = `/program/${at.bus}/${at.index}`;
  const ch = ctx.value(base);
  const body = ctx.ui.channelTab === 'advanced'
    ? h('div', { class: 'card-row' },
      limiterCard(ctx, at, base),
      compressorCard(ctx, at, base),
      ch.sends && mixCard(ctx, base),
      ch.fir && firCard(ctx, base))
    : [stripCard(ctx, at, base), eqCard(ctx, at, base)];
  return h('div', { class: 'channel-page' }, header(ctx, at, ch), tabStrip(ctx), body);
}

/** Tabs that switch the page between its General and Advanced cards. The choice holds for every channel. */
function tabStrip(ctx) {
  return h('div', { class: 'subtabs', role: 'tablist' }, CHANNEL_TABS.map(([id, label]) => {
    const current = ctx.ui.channelTab === id;
    return h('button', {
      class: `subtab${current ? ' current' : ''}`,
      type: 'button',
      role: 'tab',
      'aria-selected': String(current),
      onclick: () => {
        ctx.ui.channelTab = id;
        ctx.go('channel');
      },
    }, label);
  }));
}

function header(ctx, at, ch) {
  const chips = ['inputs', 'outputs'].map(bus => h('div', { class: 'chip-group' }, [0, 1, 2, 3].map(i => chip(ctx, bus, i, at))));
  const paste = button('Paste', () => ctx.apply({ op: 'paste', channel: at }), { icon: icon('paste') });
  ctx.on(v => {
    paste.disabled = !v.clipboard;
    paste.title = v.clipboard ? `Paste ${v.clipboard} here (Ctrl+V). Name, mute, source and routing are kept.` : 'Copy a channel first';
  });
  const sections = SECTIONS.filter(([id]) => (id !== 'sends' || ch.sends) && (id !== 'fir' || ch.fir));
  const reset = menu('Reset…', sections, section => ctx.apply({ op: 'reset', channel: at, section }), {
    title: 'Restore one block of this channel to its defaults. Undo works.',
  });
  return h('div', { class: 'channel-head' },
    chips,
    h('div', { class: 'spacer' }),
    button('Copy', () => ctx.apply({ op: 'copy', channel: at }), { icon: icon('copy'), title: 'Copy this channel (Ctrl+C)' }),
    paste,
    reset);
}

function chip(ctx, bus, i, at) {
  const current = bus === at.bus && i === at.index;
  const name = h('span', { class: 'chip-name' });
  const el = h('button', { class: `chip${current ? ' current' : ''}`, type: 'button', onclick: () => ctx.go('channel', { bus, index: i }) },
    h('span', { class: 'chip-label' }, channelLabel(bus, i)), name);
  ctx.on(() => {
    const ch = ctx.value(`/program/${bus}/${i}`);
    name.textContent = ch.name;
    el.classList.toggle('muted', ch.mute);
    el.classList.toggle('linked', ctx.value(linkPointer(bus, i)));
  });
  return el;
}

function stripCard(ctx, at, base) {
  const outputs = at.bus === 'outputs';
  const [a, b] = [channelLabel(at.bus, at.index & ~1), channelLabel(at.bus, at.index | 1)];
  const level = meter({ horizontal: true });
  ctx.onMeters(m => level.set(m[at.bus][at.index]));
  return card(channelLabel(at.bus, at.index), { cls: 'strip-card' },
    h('div', { class: 'row' },
      field('Name', text(ctx, `${base}/name`, { max: ctx.catalog.name_max })),
      !outputs && field('Source', select(ctx, `${base}/source`, ctx.catalog.input_sources)),
      num(ctx, `${base}/gain_db`, 'channel.gain_db', { label: 'Gain', sign: true }),
      h('div', { class: 'row tight delay' },
        delay(ctx, `${base}/delay_ms`, { label: 'Delay' }),
        preference(ctx, 'delayUnit', DELAY_UNIT_NAMES, { title: 'Show delays in milliseconds, metres or feet' })),
      h('div', { class: 'row tight' },
        toggle(ctx, `${base}/mute`, 'Mute', { variant: 'mute', title: 'Mute (M)' }),
        outputs && toggle(ctx, `${base}/polarity_inverted`, 'Ø Invert', { variant: 'warn', title: 'Invert polarity' }),
        toggle(ctx, linkPointer(at.bus, at.index), [icon('link', 14), ` ${a} + ${b}`], {
          title: `Link ${a} and ${b}: an edit to one applies to both. Linking copies ${a} onto ${b}.`,
        })),
      field('Level', level.el)));
}

function eqCard(ctx, at, base) {
  const graph = freqGraph({
    dbMin: -24,
    dbMax: 18,
    freqs: FREQS,
    height: 280,
    curves: () => eqCurves(ctx.value(base)),
    handles: () => eqHandles(ctx, base),
  });
  ctx.on(graph.redraw);
  const help = h('span', { class: 'hint' }, 'Drag a point: frequency and gain · Wheel: Q · Double-click: 0 dB · Shift: fine');
  const qMode = preference(ctx, 'qMode', ['Q', 'BW'], { title: 'Show the width of PEQ bands as Q or as bandwidth in octaves' });
  const held = h('p', { class: 'hint held-note' }, 'Bands with a yellow dot are not sent to the unit: their address was never seen in a capture. Allow unverified frames on the Unit page to send them.');
  ctx.on(v => {
    held.hidden = !v.link?.held_bands.some(b => b.startsWith(`${base}/peq/`));
  });
  return card('EQ', { actions: [help, rewMenu(ctx, at, base), qMode], cls: 'eq-card' }, graph.el, bandTable(ctx, base), held);
}

/** Menu that exchanges the PEQ at `base` with REW (Room EQ Wizard), as its filter table. */
function rewMenu(ctx, at, base) {
  const read = text => peqFromRew(parseRew(text), ctx.catalog.peq_default, ctx.catalog.ranges);
  const label = channelLabel(at.bus, at.index);
  const actions = {
    paste: () => askPaste({
      title: `Paste REW filters into ${label}`,
      body: 'Paste the filter table copied from REW (Ctrl+V). It replaces the PEQ; undo works.',
      parse: read,
    }).then(rew => applyRew(ctx, label, base, rew)),
    load: async () => {
      const file = await pickFile('REW filters', ['txt']);
      if (file) await applyRew(ctx, label, base, read(await file.text()));
    },
    save: async () => {
      const name = `${ctx.view.device.settings.unit_name}_${label}_REW.txt`.replace(/[^\w.-]+/g, '_');
      const saved = await saveTextFile(name, peqToRew(ctx.value(`${base}/peq`)), { kind: 'REW filters', extensions: ['txt'] });
      if (saved) ctx.notify(`Saved ${saved}`);
    },
  };
  const items = [['paste', 'Paste filters…'], ['load', 'Load file…'], ['save', 'Save file…']];
  return menu('REW…', items, id => actions[id]().catch(err => ctx.notify(errorText(err), true)), {
    title: 'Exchange this PEQ with REW (Room EQ Wizard) as a filter table',
  });
}

/** Writes `rew` (from `peqFromRew`) to the PEQ at `base` of channel `label`, as one undo step. If `rew` is null, does nothing. */
async function applyRew(ctx, label, base, rew) {
  if (!rew || !(await ctx.set(`${base}/peq`, rew.peq))) return;
  const clamped = rew.clamped.length ? ` Clamped to the PEQ range: ${rew.clamped.join(', ')}.` : '';
  ctx.notify(`Loaded ${rew.count} REW filter${rew.count === 1 ? '' : 's'} into ${label}.${clamped}`);
}

/** Returns the curves of channel `ch`: each active band faintly, the HPF and LPF, then the sum. */
function eqCurves(ch) {
  const bands = ch.peq.flatMap((band, i) => {
    if (!band.enabled || (hasGain(band.kind) && band.gain_db === 0) || band.kind === 'AllPass') return [];
    return [{ db: FREQS.map(f => bandDb(band, f)), color: bandColor(i, 0.7), fill: bandColor(i, 0.08), width: 1 }];
  });
  const pass = [[ch.hpf, true], [ch.lpf, false]]
    .filter(([filter]) => filter.enabled)
    .map(([filter, high]) => ({ db: FREQS.map(f => passDb(filter, f, high)), color: 'rgba(201, 206, 214, 0.45)', width: 1, dash: [4, 3] }));
  return [...bands, ...pass, { db: responseDb(ch, FREQS), color: '#ffffff', width: 2 }];
}

function eqHandles(ctx, base) {
  const ch = ctx.value(base);
  const selected = ctx.ui.band;
  const handles = ch.peq.map((band, i) => {
    const p = `${base}/peq/${i}`;
    const gain = hasGain(band.kind);
    return {
      key: i,
      f: band.freq_hz,
      db: gain ? band.gain_db : 0,
      fixedY: !gain,
      color: bandColor(i),
      label: String(i + 1),
      hollow: !band.enabled,
      selected: selected === i,
      info: `${i + 1} · ${band.kind} · ${fmtHz(band.freq_hz)}${gain ? ` · ${signed(band.gain_db)} dB` : ''} · Q ${band.q.toFixed(1)}${isHeld(ctx.view, p) ? ' · not sent' : ''}`,
      select: () => selectBand(ctx, i),
      drag: (f, db) => ctx.setMany([
        { pointer: `${p}/freq_hz`, value: quantize(f, ctx.range('peq.freq_hz')) },
        ...(gain ? [{ pointer: `${p}/gain_db`, value: quantize(db, ctx.range('peq.gain_db')) }] : []),
      ]),
      wheel: dir => ctx.set(`${p}/q`, quantize(band.q * 2 ** (dir / 6), ctx.range('peq.q'))),
      reset: () => gain && ctx.set(`${p}/gain_db`, 0),
    };
  });
  for (const [key, high] of [['hpf', true], ['lpf', false]]) {
    const filter = ch[key];
    if (!filter.enabled) continue;
    handles.push({
      key,
      f: filter.freq_hz,
      db: passDb(filter, filter.freq_hz, high),
      fixedY: true,
      color: PASS_COLOR,
      label: high ? 'HP' : 'LP',
      selected: selected === key,
      info: `${key.toUpperCase()} · ${filter.kind} · ${fmtHz(filter.freq_hz)}`,
      select: () => selectBand(ctx, key),
      drag: f => ctx.set(`${base}/${key}/freq_hz`, quantize(f, ctx.range(`${key}.freq_hz`))),
    });
  }
  return handles;
}

/** Highlights band `key` (0–9, 'hpf' or 'lpf') in the graph and the table. */
function selectBand(ctx, key) {
  if (ctx.ui.band === key) return;
  ctx.ui.band = key;
  ctx.refresh();
}

/** One column per filter, left to right as on the graph: HPF, bands 1–10, LPF. */
function bandTable(ctx, base) {
  const labels = h('div', { class: 'band-col labels' }, ['', 'On', 'Type', 'Freq', 'Gain', ctx.ui.qMode].map(t => h('span', { class: 'cell' }, t)));
  return h('div', { class: 'bands' },
    labels,
    passColumn(ctx, base, 'hpf'),
    Array.from({ length: 10 }, (_, i) => bandColumn(ctx, base, i)),
    passColumn(ctx, base, 'lpf'));
}

function column(ctx, key, head, cells, enabledPointer) {
  const col = h('div', { class: 'band-col' }, head, cells);
  col.addEventListener('pointerdown', () => selectBand(ctx, key));
  col.addEventListener('focusin', () => selectBand(ctx, key));
  ctx.on(() => {
    col.classList.toggle('selected', ctx.ui.band === key);
    col.classList.toggle('disabled', !ctx.value(enabledPointer));
  });
  return col;
}

function bandColumn(ctx, base, i) {
  const p = `${base}/peq/${i}`;
  const head = h('div', { class: 'band-head', style: { '--c': bandColor(i) } }, String(i + 1));
  ctx.on(v => {
    const held = isHeld(v, p);
    head.classList.toggle('held', held);
    head.title = held ? HELD : '';
  });
  return column(ctx, i, head, [
    toggle(ctx, `${p}/enabled`, 'On', { title: `Band ${i + 1} on or off` }),
    select(ctx, `${p}/kind`, ctx.catalog.peq_types, { format: t => SHORT_TYPES[t] ?? t }),
    num(ctx, `${p}/freq_hz`, 'peq.freq_hz'),
    num(ctx, `${p}/gain_db`, 'peq.gain_db', { sign: true, disabled: () => !hasGain(ctx.value(`${p}/kind`)) }),
    num(ctx, `${p}/q`, 'peq.q', { display: ctx.ui.qMode === 'BW' ? bwDisplay : undefined }),
  ], `${p}/enabled`);
}

function passColumn(ctx, base, key) {
  const p = `${base}/${key}`;
  const head = h('div', { class: 'band-head pass', style: { '--c': PASS_COLOR } }, key.toUpperCase());
  return column(ctx, key, head, [
    toggle(ctx, `${p}/enabled`, 'On', { title: `${key.toUpperCase()} on or off` }),
    select(ctx, `${p}/kind`, ctx.catalog.pass_kinds, { format: shortPass }),
    num(ctx, `${p}/freq_hz`, `${key}.freq_hz`),
    h('span', { class: 'cell' }),
    h('span', { class: 'cell' }),
  ], `${p}/enabled`);
}

function limiterCard(ctx, at, base) {
  const p = `${base}/limiter`;
  const bar = h('div', { class: 'gr-fill' });
  const value = h('span', { class: 'gr-text' }, '0.0 dB');
  ctx.onMeters(m => {
    const gr = m[at.bus][at.index].gr_db;
    bar.style.width = `${clamp(gr / 24, 0, 1) * 100}%`;
    value.textContent = `${gr > 0.05 ? '−' : ''}${gr.toFixed(1)} dB`;
  });
  return card('Limiter', {},
    h('div', { class: 'row' },
      num(ctx, `${p}/threshold_dbu`, 'limiter.threshold_dbu', { label: 'Threshold', sign: true }),
      num(ctx, `${p}/attack_ms`, 'limiter.attack_ms', { label: 'Attack' }),
      num(ctx, `${p}/release_ms`, 'limiter.release_ms', { label: 'Release' })),
    h('div', { class: 'gr', title: 'Compressor and limiter together' },
      h('span', { class: 'field-label' }, 'Gain reduction'), h('div', { class: 'gr-bar' }, bar), value));
}

function compressorCard(ctx, at, base) {
  const p = `${base}/compressor`;
  const level = meter({ horizontal: true });
  ctx.onMeters(m => level.set(m[at.bus][at.index]));
  const headings = ['', 'On', 'Band', 'Freq', 'Q', 'Threshold', 'Attack', 'Release', 'Ratio'];
  const rows = [0, 1, 2, 3].map(k => {
    const b = `${p}/bands/${k}`;
    const fullRange = () => ctx.value(`${b}/filter`) === 'Full Range';
    const row = h('div', { class: 'comp-row' },
      h('span', { class: 'comp-n' }, String(k + 1)),
      toggle(ctx, `${b}/enabled`, 'On'),
      select(ctx, `${b}/filter`, ctx.catalog.comp_filters),
      num(ctx, `${b}/freq_hz`, 'comp.freq_hz', { disabled: fullRange }),
      num(ctx, `${b}/q`, 'comp.q', { disabled: fullRange }),
      num(ctx, `${b}/threshold_dbu`, 'comp.threshold_dbu', { sign: true }),
      num(ctx, `${b}/attack_ms`, 'comp.attack_ms'),
      num(ctx, `${b}/release_ms`, 'comp.release_ms'),
      num(ctx, `${b}/ratio`, 'comp.ratio'));
    ctx.on(() => row.classList.toggle('disabled', !ctx.value(`${b}/enabled`)));
    return row;
  });
  const blc = toggle(ctx, `${p}/blc`, 'BLC', { title: 'The "BLC" switch of ALLControl. What it does on the unit is unknown.' });
  return card('Compressor', { actions: [level.el, blc], cls: 'wide' },
    h('div', { class: 'comp-row comp-head' }, headings.map(t => h('span', {}, t))),
    rows);
}

function mixCard(ctx, base) {
  const rows = [0, 1, 2, 3].map(i => {
    const s = `${base}/sends/${i}`;
    const name = h('span', { class: 'mix-name' });
    ctx.on(() => {
      name.textContent = fullName('inputs', i, ctx.value(`/program/inputs/${i}/name`));
    });
    return h('div', { class: 'mix-row' },
      name,
      toggle(ctx, `${s}/mute`, 'Routed', { invert: true }),
      num(ctx, `${s}/gain_db`, 'send.gain_db', { sign: true, disabled: () => ctx.value(`${s}/mute`) }));
  });
  return card('Mix into this output', { actions: [button('Matrix', () => ctx.go('routing'), { icon: icon('routing') })] }, rows);
}

function firCard(ctx, base) {
  const p = `${base}/fir`;
  const file = h('span', { class: 'fir-file' });
  ctx.on(() => {
    file.textContent = ctx.value(`${p}/coefficients`);
  });
  const unknown = name => () => ctx.notify(`Mock: ALLControl has a ${name} button, but what it does on the unit is unknown. Nothing changed.`);
  const load = async () => {
    const picked = await pickFile('FIR coefficients', ['txt', 'csv', 'fir']);
    if (picked) ctx.set(`${p}/coefficients`, picked.name);
  };
  return card('FIR', { actions: [toggle(ctx, `${p}/enabled`, 'On')] },
    h('div', { class: 'row' },
      field('Taps', select(ctx, `${p}/taps`, ctx.catalog.fir_taps, { parse: Number })),
      field('Coefficients', h('div', { class: 'row tight' },
        file,
        button('Load…', load, { icon: icon('open') }),
        button('Clear', () => ctx.set(`${p}/coefficients`, 'None')))),
      h('div', { class: 'row tight' },
        button('Calculate', unknown('CALC'), { title: 'ALLControl: CALC' }),
        button('Apply', unknown('APPLY'), { title: 'ALLControl: APPLY' }))),
    h('p', { class: 'hint' }, 'Mock: only the file name is kept. The unit’s coefficient format is unknown.'));
}
