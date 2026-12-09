/**
 * GUI for ADMARK AD42/AD442 units: two mock units, and live units connected by address.
 *
 * All unit state lives in Rust (zerodsp-core). This file holds the window chrome, the edit queue,
 * keyboard shortcuts, and the polling of meters and of live units' links. Pages are functions `build(ctx) → Node`; they bind their
 * controls through `ctx` (see `makeCtx`) and are rebuilt only when the page, channel or unit changes.
 */
import { call, isTauri } from './backend.js';
import { h, icon } from './dom.js';
import { buildInfo } from './info.js';
import { channelLabel, errorText, getAt } from './util.js';
import { ask } from './widgets.js';
import channel from './pages/channel.js';
import crossover from './pages/crossover.js';
import device from './pages/device.js';
import overview from './pages/overview.js';
import presets from './pages/presets.js';
import routing from './pages/routing.js';

const PAGES = [
  { id: 'overview', label: 'Overview', icon: 'mixer', build: overview },
  { id: 'channel', label: 'Channel', icon: 'channel', build: channel },
  { id: 'routing', label: 'Routing', icon: 'routing', build: routing },
  { id: 'crossover', label: 'Crossover', icon: 'crossover', build: crossover },
  { id: 'presets', label: 'Presets', icon: 'presets', build: presets },
  { id: 'device', label: 'Unit', icon: 'device', build: device },
];
const CHANNELS = ['inputs', 'outputs'].flatMap(bus => [0, 1, 2, 3].map(index => ({ bus, index })));
const SHORTCUTS = [
  ['Ctrl+Z, Ctrl+Shift+Z', 'Undo, redo'],
  ['Alt+1 … Alt+6', 'Switch page'],
  ['[ and ]', 'Previous or next channel'],
  ['M', 'Mute or unmute the channel (channel page)'],
  ['Ctrl+C, Ctrl+V', 'Copy or paste a whole channel (channel page)'],
  ['Drag a value', 'Change it; 300 px sweep the whole range'],
  ['Wheel, ↑ ↓', 'One step'],
  ['Shift, Ctrl', '10× finer, 10× coarser'],
  ['Click, then type', 'Enter a value: “-6”, “1.2k”'],
  ['Double-click', 'Back to the default'],
  ['EQ graph', 'Drag a point: frequency and gain. Wheel: Q'],
];
const STORE_KEY = 'zerodsp-mock-ui';
const METER_MS = 80;
/** Refresh period of the link state of live units. */
const LINK_MS = 500;
const MESSAGE_MS = 8000;

const state = {
  catalog: null,
  devices: [],
  id: null,
  view: null,
  page: 'overview',
  channel: { bus: 'outputs', index: 0 },
  /** Selected EQ band on the channel page: 0–9, 'hpf' or 'lpf'. */
  band: 0,
  /** Display preferences, kept between runs. */
  delayUnit: 'ms',
  qMode: 'Q',
  channelTab: 'general',
};
const PREFERENCES = { delayUnit: ['ms', 'm', 'ft'], qMode: ['Q', 'BW'], channelTab: ['general', 'advanced'] };
const chrome = { updaters: [], meters: [] };
let page = { updaters: [], meters: [] };
let messageEl = null;
let messageTimer = 0;
const $ = id => document.getElementById(id);

/**
 * Returns the context given to page builders. `hooks` collects the page's callbacks:
 * `on(fn)` runs `fn(view)` after every change, `onMeters(fn)` runs `fn(meters)` on each meter poll.
 */
function makeCtx(hooks) {
  return {
    catalog: state.catalog,
    ui: state,
    get id() { return state.id; },
    get view() { return state.view; },
    range(key) {
      const range = state.catalog.ranges[key];
      if (!range) throw new Error(`unknown range ${key}`);
      return range;
    },
    value: pointer => getAt(state.view.device, pointer),
    set: (pointer, value) => enqueue({ op: 'set', pointer, value }),
    setMany: changes => enqueue({ op: 'set_many', changes }),
    apply: op => enqueue(op),
    command: (cmd, args = {}) => schedule(cmd, args),
    disconnect,
    on: fn => hooks.updaters.push(fn),
    onMeters: fn => hooks.meters.push(fn),
    refresh: update,
    go,
    notify,
    ask,
  };
}

// Edit queue: one request in flight at a time, in order.

const queue = [];
let draining = false;

/** Returns the key under which `op` may replace a queued edit of the same fields, or null. */
function opKey(op) {
  if (op.op === 'set') return op.pointer;
  if (op.op === 'set_many') return op.changes.map(c => c.pointer).join('|');
  return null;
}

/**
 * Sends `op` to the current unit after the queued ones. If the last queued, unsent op edits the
 * same fields, `op` replaces it: a fast drag sends only what the backend can take.
 * Resolves to the new view, or to null if the op failed (the error is shown in the status bar).
 */
const enqueue = op => schedule('apply', { op }, opKey(op));

/**
 * Calls Rust command `cmd` on the current unit with `args`, after the queued calls. `cmd` returns a view.
 * If `key` is set and the last queued call has the same key, the new call replaces it.
 */
function schedule(cmd, args, key = null) {
  return new Promise(resolve => {
    const last = queue.at(-1);
    if (key && last && last.key === key && last.id === state.id) {
      last.args = args;
      last.done.push(resolve);
    } else {
      queue.push({ id: state.id, cmd, args, key, done: [resolve] });
    }
    if (!draining) drain();
  });
}

async function drain() {
  draining = true;
  while (queue.length) {
    const job = queue.shift();
    let view = null;
    try {
      view = await call(job.cmd, { id: job.id, ...job.args });
      if (job.id === state.id) receive(view);
    } catch (err) {
      notify(errorText(err), true);
      if (job.id === state.id) receive(await call('view', { id: job.id }).catch(() => state.view));
    }
    for (const resolve of job.done) resolve(view);
  }
  draining = false;
}

/** Count of views received from edits, so that a slower link poll does not overwrite a newer view. */
let received = 0;

function receive(view) {
  received += 1;
  state.view = view;
  if (view.message) notify(view.message);
  const summary = state.devices.find(d => d.id === state.id);
  if (summary) Object.assign(summary, { unit_name: view.device.settings.unit_name, standby: view.device.settings.standby });
  update();
}

function update() {
  for (const fn of chrome.updaters) fn(state.view);
  for (const fn of page.updaters) fn(state.view);
}

// Navigation.

/** Shows page `pageId`, on channel `channel` if given. */
function go(pageId, channel) {
  const samePage = pageId === state.page;
  if (channel) state.channel = channel;
  state.page = pageId;
  mount(!samePage);
}

/** Rebuilds the current page. If `toTop`, scrolls back to the top. */
function mount(toTop = true) {
  page = { updaters: [], meters: [] };
  const def = PAGES.find(p => p.id === state.page) ?? PAGES[0];
  let content;
  try {
    content = def.build(makeCtx(page));
  } catch (err) {
    console.error(err);
    page = { updaters: [], meters: [] };
    content = h('pre', { class: 'error-box' }, `This page failed to build.\n${err?.stack ?? err}`);
  }
  $('main').replaceChildren(content);
  if (toTop) $('main').scrollTop = 0;
  update();
  save();
}

async function selectDevice(id) {
  if (id === state.id) return;
  try {
    state.view = await call('view', { id });
    state.id = id;
    mount();
  } catch (err) {
    notify(errorText(err), true);
  }
}

/** Closes the connection to the current live unit, removes it, and shows the first unit. */
async function disconnect() {
  try {
    const id = state.id;
    await call('disconnect', { id });
    state.devices = await call('devices');
    state.id = null;
    await selectDevice(state.devices[0].id);
    notify(`Disconnected from ${id}.`);
  } catch (err) {
    notify(errorText(err), true);
  }
}

/** Asks for the address and model of a unit, connects to it and shows it. */
async function connect() {
  const address = h('input', { class: 'text', placeholder: '192.168.1.50 or host:port', spellcheck: false, autocomplete: 'off', required: true });
  const model = h('select', {}, ['AD42', 'AD442'].map(m => h('option', { value: m }, m)));
  const unverified = h('input', { type: 'checkbox' });
  const cancel = h('button', { class: 'btn', type: 'button' }, 'Cancel');
  const dialog = h('dialog', { class: 'ask' },
    h('form', { method: 'dialog' },
      h('h3', {}, 'Connect to a unit'),
      h('p', {}, 'The unit’s settings cannot be read back. The GUI starts from the defaults and sends what you change. Send all on the Unit page makes the unit match the GUI.'),
      h('div', { class: 'connect-form' },
        address,
        model,
        h('label', { class: 'check' }, unverified, 'Send frames never seen in a capture')),
      h('div', { class: 'ask-buttons' }, cancel, h('button', { class: 'btn primary', value: 'ok' }, 'Connect'))));
  const answer = new Promise(resolve => {
    cancel.addEventListener('click', () => dialog.close(''));
    dialog.addEventListener('close', () => {
      resolve(dialog.returnValue === 'ok');
      dialog.remove();
    });
  });
  document.body.append(dialog);
  dialog.showModal();
  address.focus();
  if (!(await answer)) return;
  try {
    const id = await call('connect', { address: address.value, model: model.value, unverified: unverified.checked });
    state.devices = await call('devices');
    await selectDevice(id);
    notify(`Connecting to ${id}.`);
  } catch (err) {
    notify(errorText(err), true);
  }
}

async function scan() {
  try {
    state.devices = await call('devices');
    notify(`Found ${state.devices.length} units. (Mock: the list is fixed.)`);
    update();
  } catch (err) {
    notify(errorText(err), true);
  }
}

/** Moves the channel page `dir` channels on, through In 1–4 then Out 1–4. */
function stepChannel(dir) {
  const i = CHANNELS.findIndex(c => c.bus === state.channel.bus && c.index === state.channel.index);
  go('channel', CHANNELS[(i + dir + CHANNELS.length) % CHANNELS.length]);
}

// Chrome: top bar, unit list, tabs, status bar. Built once; updated through `chrome.updaters`.

function buildChrome() {
  const ctx = makeCtx(chrome);
  $('top').replaceChildren(...topBar(ctx));
  $('tabs').replaceChildren(...tabBar(ctx));
  $('status').replaceChildren(...statusBar(ctx));
  let shown = '';
  ctx.on(() => {
    const signature = JSON.stringify([state.id, state.devices]);
    if (signature !== shown) {
      shown = signature;
      renderUnits();
    }
  });
}

const iconButton = (name, title, onClick) => h('button', { class: 'icon-btn', type: 'button', title, onclick: onClick }, icon(name, 18));

function topBar(ctx) {
  const name = h('span', { class: 'unit-name' });
  const model = h('span', { class: 'badge' });
  const ip = h('span', { class: 'dim' });
  const link = h('span', { class: 'pill' });
  const preset = h('button', { class: 'pill preset', type: 'button', title: 'Presets (Alt+5)', onclick: () => go('presets') });
  const undo = iconButton('undo', 'Undo (Ctrl+Z)', () => enqueue({ op: 'undo' }));
  const redo = iconButton('redo', 'Redo (Ctrl+Shift+Z)', () => enqueue({ op: 'redo' }));
  const identify = iconButton('blink', 'Identify: blink the front panel', () => enqueue({ op: 'identify' }));
  const standby = iconButton('power', '', () => ctx.set('/settings/standby', !ctx.value('/settings/standby')));
  standby.classList.add('standby');
  const info = iconButton('info', 'Info: quickstart, manual, licenses', openInfo);
  ctx.on(v => {
    const { info, settings } = v.device;
    name.textContent = settings.unit_name;
    model.textContent = info.model;
    ip.textContent = info.ip;
    link.textContent = !info.online ? 'Offline' : info.synced ? 'Online · in sync' : 'Online · syncing';
    link.className = `pill ${!info.online ? 'bad' : info.synced ? 'ok' : 'warn'}`;
    const slot = v.active_preset;
    preset.textContent = slot == null ? 'No preset' : `Preset ${slot + 1} · ${v.presets[slot] ?? ''}${v.modified ? ' · modified' : ''}`;
    preset.classList.toggle('modified', v.modified);
    undo.disabled = !v.can_undo;
    redo.disabled = !v.can_redo;
    standby.setAttribute('aria-pressed', String(settings.standby));
    standby.title = settings.standby ? 'Wake the unit' : 'Put the unit in standby';
  });
  return [
    h('div', { class: 'brand' }, 'ZeroDSP'),
    h('div', { class: 'unit' }, name, model, ip),
    link,
    h('div', { class: 'spacer' }),
    preset,
    h('div', { class: 'btn-group' }, undo, redo),
    identify,
    standby,
    info,
  ];
}

function tabBar(ctx) {
  const tabs = PAGES.map((p, i) => {
    const label = h('span', {}, p.label);
    const tab = h('button', { class: 'tab', type: 'button', title: `${p.label} (Alt+${i + 1})`, onclick: () => go(p.id) }, icon(p.icon), label);
    ctx.on(() => {
      tab.classList.toggle('current', state.page === p.id);
      if (p.id === 'channel') label.textContent = `Channel · ${channelLabel(state.channel.bus, state.channel.index)}`;
    });
    return tab;
  });
  const asleep = h('button', { class: 'pill warn', type: 'button', title: 'Wake the unit', onclick: () => ctx.set('/settings/standby', false) },
    icon('power', 14), ' Standby: outputs are silent. Wake');
  ctx.on(v => {
    asleep.hidden = !v.device.settings.standby;
  });
  return [...tabs, h('div', { class: 'spacer' }), asleep];
}

function statusBar(ctx) {
  messageEl = h('span', { class: 'message' });
  const clip = h('span', { class: 'dim' });
  ctx.on(v => {
    clip.textContent = v.clipboard ? `Clipboard: ${v.clipboard}` : '';
  });
  const badge = h('span', { class: 'mock-badge' });
  ctx.on(v => {
    badge.textContent = v.link ? 'LIVE' : isTauri ? 'MOCK' : 'MOCK · browser preview';
    badge.title = v.link ? `Changes are sent to ${v.link.address}.` : 'No unit is contacted. Every change stays in this app.';
    badge.classList.toggle('live', Boolean(v.link));
  });
  return [
    badge,
    messageEl,
    h('span', { class: 'spacer' }),
    clip,
    h('button', { class: 'link', type: 'button', onclick: showShortcuts }, 'Shortcuts (?)'),
  ];
}

function renderUnits() {
  const units = state.devices.map(d => h('button', {
    class: `unit-item${d.id === state.id ? ' current' : ''}`,
    type: 'button',
    title: d.id,
    onclick: () => selectDevice(d.id),
  },
  h('span', { class: `dot ${!d.online ? 'bad' : d.standby ? 'warn' : 'ok'}` }),
  h('span', { class: 'unit-text' }, h('strong', {}, d.unit_name), h('small', {}, `${d.model} · ${d.ip} · ${d.link ? 'live' : 'mock'}`))));
  $('side').replaceChildren(
    h('div', { class: 'side-head' },
      h('span', {}, 'Units'),
      h('div', { class: 'btn-group' }, iconButton('plus', 'Connect to a unit by address', connect), iconButton('search', 'Scan the network (mock)', scan))),
    ...units,
    h('p', { class: 'side-note' }, 'Mock units are shaped like the captured AD42 and AD442: nothing is sent to them. + connects to a real unit or the simulator.'));
}

/** Shows `text` in the status bar, in red if `error`. It fades after a while. */
function notify(text, error = false) {
  if (!messageEl) {
    console[error ? 'error' : 'log'](text);
    return;
  }
  messageEl.textContent = text;
  messageEl.classList.toggle('error', error);
  messageEl.classList.remove('fade');
  clearTimeout(messageTimer);
  messageTimer = setTimeout(() => messageEl.classList.add('fade'), error ? 2 * MESSAGE_MS : MESSAGE_MS);
}

function showShortcuts() {
  const dialog = h('dialog', { class: 'ask shortcuts' },
    h('form', { method: 'dialog' },
      h('h3', {}, 'Shortcuts'),
      h('dl', {}, SHORTCUTS.flatMap(([keys, what]) => [h('dt', {}, h('kbd', {}, keys)), h('dd', {}, what)])),
      h('div', { class: 'ask-buttons' }, h('button', { class: 'btn primary', value: 'ok' }, 'Close'))));
  dialog.addEventListener('close', () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
}

// Info: replaces the whole window until Back or Esc. The units' pages keep their state behind it.

function openInfo() {
  if ($('info')) return;
  $('app').hidden = true;
  document.body.append(buildInfo(closeInfo));
}

function closeInfo() {
  $('info')?.remove();
  $('app').hidden = false;
}

function onKey(e) {
  if (document.querySelector('dialog[open]')) return;
  if ($('info')) {
    // No shortcut reaches the hidden pages: M would mute a channel out of sight.
    if (e.key === 'Escape') {
      e.preventDefault();
      closeInfo();
    }
    return;
  }
  const mod = e.ctrlKey || e.metaKey;
  const key = e.key.toLowerCase();
  if (e.altKey && !mod && /^Digit[1-6]$/.test(e.code)) {
    e.preventDefault();
    go(PAGES[Number(e.code.slice(5)) - 1].id);
    return;
  }
  if (e.target instanceof Element && e.target.matches('input, textarea, select')) return;
  const onChannel = state.page === 'channel';
  let handled = true;
  if (mod && key === 'z') enqueue({ op: e.shiftKey ? 'redo' : 'undo' });
  else if (mod && key === 'y') enqueue({ op: 'redo' });
  else if (mod && key === 'c' && onChannel && window.getSelection().isCollapsed) enqueue({ op: 'copy', channel: state.channel });
  else if (mod && key === 'v' && onChannel) enqueue({ op: 'paste', channel: state.channel });
  else if (mod || e.altKey) handled = false;
  else if (e.key === '[' || e.key === ']') stepChannel(e.key === ']' ? 1 : -1);
  else if (key === 'm' && onChannel) {
    const pointer = `/program/${state.channel.bus}/${state.channel.index}/mute`;
    enqueue({ op: 'set', pointer, value: !getAt(state.view.device, pointer) });
  } else if (e.key === '?') showShortcuts();
  else handled = false;
  if (handled) e.preventDefault();
}

// Meters: polled while the page shows any.

let metering = false;
async function pollMeters() {
  if (metering || !page.meters.length || document.hidden || $('app').hidden || state.view.link) return;
  metering = true;
  try {
    const levels = await call('meters', { id: state.id });
    for (const fn of page.meters) fn(levels);
  } catch {
    // A missed meter frame is harmless; the next poll retries.
  } finally {
    metering = false;
  }
}

// Links: while a live unit exists, its state is polled. The view is reloaded when the current unit's state changes.

let linkSeen = '';
async function pollLinks() {
  if (!state.devices.some(d => d.link) || draining) return;
  try {
    const devices = await call('devices');
    const seen = JSON.stringify(devices);
    if (seen === linkSeen) return;
    linkSeen = seen;
    state.devices = devices;
    if (devices.some(d => d.id === state.id && d.link)) {
      const [id, before] = [state.id, received];
      const view = await call('view', { id });
      // An edit answered meanwhile carries a newer view.
      if (received === before && id === state.id) state.view = view;
    }
    update();
  } catch {
    // The next poll retries.
  }
}

// Start-up.

function save() {
  try {
    const { id, page: pageId, channel: ch } = state;
    const preferences = Object.fromEntries(Object.keys(PREFERENCES).map(key => [key, state[key]]));
    localStorage.setItem(STORE_KEY, JSON.stringify({ id, page: pageId, channel: ch, ...preferences }));
  } catch {
    // Storage may be disabled; the UI then simply starts on the overview.
  }
}

function restore() {
  try {
    return JSON.parse(localStorage.getItem(STORE_KEY)) ?? {};
  } catch {
    return {};
  }
}

async function start() {
  try {
    const saved = restore();
    [state.catalog, state.devices] = await Promise.all([call('catalog'), call('devices')]);
    state.id = state.devices.some(d => d.id === saved.id) ? saved.id : state.devices[0]?.id;
    if (!state.id) throw new Error('The session has no unit.');
    if (PAGES.some(p => p.id === saved.page)) state.page = saved.page;
    if (CHANNELS.some(c => c.bus === saved.channel?.bus && c.index === saved.channel?.index)) state.channel = saved.channel;
    for (const [key, options] of Object.entries(PREFERENCES)) if (options.includes(saved[key])) state[key] = saved[key];
    state.view = await call('view', { id: state.id });
  } catch (err) {
    document.body.replaceChildren(h('div', { class: 'fatal' }, h('h1', {}, 'The GUI could not start'), h('pre', {}, errorText(err))));
    return;
  }
  buildChrome();
  mount();
  document.addEventListener('keydown', onKey);
  setInterval(pollMeters, METER_MS);
  setInterval(pollLinks, LINK_MS);
}

start();
