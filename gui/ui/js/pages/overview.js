/** Overview: every input and output strip at once, with meters, faders, mutes and pair links. */
import { h, icon } from '../dom.js';
import { logFreqs, responseDb } from '../eq.js';
import { sparkline } from '../graph.js';
import { channelLabel, linkPointer } from '../util.js';
import { delay, fader, meter, num, select, toggle } from '../widgets.js';

const THUMB_FREQS = logFreqs(96);

export default function overview(ctx) {
  return h('div', { class: 'overview' }, bus(ctx, 'inputs', 'Inputs'), bus(ctx, 'outputs', 'Outputs'));
}

function bus(ctx, name, title) {
  const pairs = [0, 2].map(i => h('div', { class: 'pair' }, strip(ctx, name, i), link(ctx, name, i), strip(ctx, name, i + 1)));
  return h('section', { class: 'bus' }, h('h2', { class: 'bus-title' }, title), h('div', { class: 'strips' }, pairs));
}

/** Link button between channel `i` and `i + 1` of `bus`. */
function link(ctx, bus, i) {
  const pointer = linkPointer(bus, i);
  const [a, b] = [channelLabel(bus, i), channelLabel(bus, i + 1)];
  const own = bus === 'outputs' ? 'name, mute and routing' : 'name, mute and source';
  const btn = h('button', {
    class: 'link-btn',
    type: 'button',
    title: `Link ${a} and ${b}: an edit to one applies to both, except ${own}.\nLinking copies ${a} onto ${b}.`,
  }, icon('link', 14));
  btn.addEventListener('click', async () => {
    const on = !ctx.value(pointer);
    if ((await ctx.set(pointer, on)) && on) ctx.notify(`${b} now follows ${a}. Undo (Ctrl+Z) restores ${b}.`);
  });
  ctx.on(() => btn.setAttribute('aria-pressed', String(ctx.value(pointer))));
  return h('div', { class: 'link-col' }, btn);
}

function strip(ctx, bus, i) {
  const base = `/program/${bus}/${i}`;
  const at = { bus, index: i };
  const open = () => ctx.go('channel', at);
  const level = meter();
  ctx.onMeters(m => level.set(m[bus][i]));

  const name = h('button', { class: 'strip-name', type: 'button', title: 'Open the channel page', onclick: open });
  const thumb = h('canvas', { class: 'thumb', width: 240, height: 80, title: 'EQ curve. Click to edit.', onclick: open });
  const source = bus === 'inputs'
    ? select(ctx, `${base}/source`, ctx.catalog.input_sources, { title: 'Input source' })
    : routeSummary(ctx, i);
  const el = h('div', { class: 'strip' },
    h('div', { class: 'strip-label' }, channelLabel(bus, i)),
    name,
    source,
    thumb,
    h('div', { class: 'strip-fader' }, fader(ctx, `${base}/gain_db`, 'channel.gain_db'), level.el),
    num(ctx, `${base}/gain_db`, 'channel.gain_db', { sign: true }),
    h('div', { class: 'strip-buttons' },
      toggle(ctx, `${base}/mute`, 'Mute', { variant: 'mute' }),
      bus === 'outputs' && toggle(ctx, `${base}/polarity_inverted`, 'Ø', { variant: 'warn', title: 'Invert polarity' })),
    delay(ctx, `${base}/delay_ms`, { label: 'Delay' }));

  ctx.on(() => {
    const ch = ctx.value(base);
    name.textContent = ch.name;
    el.classList.toggle('muted', ch.mute);
    el.classList.toggle('linked', ctx.value(linkPointer(bus, i)));
    sparkline(thumb, responseDb(ch, THUMB_FREQS));
  });
  return el;
}

/** Button listing the inputs routed to output `o`; it opens the routing page. */
function routeSummary(ctx, o) {
  const btn = h('button', { class: 'route-summary', type: 'button', title: 'Inputs mixed into this output. Click to edit.', onclick: () => ctx.go('routing') });
  ctx.on(() => {
    const routed = ctx.value(`/program/outputs/${o}/sends`).flatMap((s, i) => (s.mute ? [] : [`In ${i + 1}`]));
    btn.textContent = routed.length ? `← ${routed.join(' + ')}` : 'No input';
    btn.classList.toggle('none', !routed.length);
  });
  return btn;
}
