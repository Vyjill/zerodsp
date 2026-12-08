/** Routing: which inputs feed which outputs, and at what level, on one grid. */
import { h } from '../dom.js';
import { channelLabel } from '../util.js';
import { button, card, num, toggle } from '../widgets.js';

const IDX = [0, 1, 2, 3];
const send = (i, o) => `/program/outputs/${o}/sends/${i}`;

export default function routing(ctx) {
  const grid = h('div', { class: 'matrix' },
    h('div', { class: 'mx-corner' }, 'Input ↓ · Output →'),
    IDX.map(o => head(ctx, 'outputs', o)),
    IDX.flatMap(i => [head(ctx, 'inputs', i), ...IDX.map(o => cell(ctx, i, o))]));
  const routeAll = route => ctx.setMany(IDX.flatMap(i => IDX.map(o => ({ pointer: `${send(i, o)}/mute`, value: !route(i, o) }))));
  const actions = [
    button('1 → 1', () => routeAll((i, o) => i === o), { title: 'Each input to the output with its number' }),
    button('All → all', () => routeAll(() => true)),
    button('Clear', () => routeAll(() => false), { title: 'Route nothing. Undo works.' }),
  ];
  return h('div', { class: 'routing' },
    card('Routing matrix', { actions },
      h('p', { class: 'hint' }, 'Click a cell to route an input to an output. Drag, scroll or type its level.'),
      grid));
}

function head(ctx, bus, i) {
  const name = h('span', { class: 'mx-name' });
  const el = h('button', { class: `mx-head ${bus}`, type: 'button', title: 'Open the channel page', onclick: () => ctx.go('channel', { bus, index: i }) },
    h('span', { class: 'mx-label' }, channelLabel(bus, i)), name);
  ctx.on(() => {
    const ch = ctx.value(`/program/${bus}/${i}`);
    name.textContent = bus === 'inputs' ? `${ch.name} · ${ch.source}` : ch.name;
    el.classList.toggle('muted', ch.mute);
  });
  return el;
}

function cell(ctx, i, o) {
  const p = send(i, o);
  const routed = () => !ctx.value(`${p}/mute`);
  const el = h('div', { class: 'mx-cell' },
    toggle(ctx, `${p}/mute`, h('span', { class: 'mx-dot' }), {
      invert: true,
      title: `${channelLabel('inputs', i)} → ${channelLabel('outputs', o)}`,
    }),
    num(ctx, `${p}/gain_db`, 'send.gain_db', { sign: true, disabled: () => !routed() }));
  ctx.on(() => el.classList.toggle('on', routed()));
  return el;
}
