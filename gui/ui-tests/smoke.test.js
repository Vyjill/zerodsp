// Smoke test of the whole GUI on a fake DOM, through the browser-preview backend.
// It catches build and wiring errors; it does not check layout. Needs ui/mock/session.json.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { installFakeDom } from './fakedom.js';

const UI = new URL('../ui/', import.meta.url);
const document = installFakeDom();
const session = JSON.parse(readFileSync(new URL('mock/session.json', UI), 'utf8'));
// A third unit, shaped as a live one: the preview cannot connect, but the pages must build for it.
const LIVE = '127.0.0.1:50675';
const link = { address: LIVE, online: true, pending: 0, answered: 3, unanswered: 0, error: null, unverified: false, held: 1, held_bands: ['/program/outputs/0/peq/3'] };
const ad42 = session.devices[0];
session.devices.push({ ...ad42, id: LIVE, ip: LIVE, link });
session.views[LIVE] = { ...structuredClone(session.views[ad42.id]), link };
const NOTICES = '<details class="license"><summary>MIT License</summary><pre>Permission is hereby granted</pre></details>';
globalThis.fetch = async url => (String(url).endsWith('licenses.html')
  ? { ok: true, text: async () => NOTICES }
  : { ok: true, json: async () => structuredClone(session) });
const errors = [];
console.error = (...args) => errors.push(args.map(a => a?.stack ?? String(a)).join(' '));

const tick = (ms = 20) => new Promise(r => setTimeout(r, ms));
const $ = s => document.querySelector(s);
const $$ = s => document.querySelectorAll(s);
const text = el => el.textContent.trim();
const tabs = () => $$('button.tab');
const subtab = label => $$('button.subtab').find(b => text(b) === label);
const units = () => $$('.unit-item');
const status = () => text($('span.message'));
const step = (name, fn) => fn().then(() => console.log(`ok   ${name}`), err => { console.log(`FAIL ${name}\n${err.stack}`); process.exitCode = 1; });

await import(new URL('js/app.js', UI));
await tick(50);

await step('starts on the overview with 8 strips', async () => {
  assert.equal($$('.strip').length, 8);
  assert.equal(units().length, 3);
  assert.equal(tabs().length, 6);
});

const checkPage = label => assert.equal($$('.error-box').length, 0, `${label}: ${$('.error-box')?.textContent}`);

await step('every page and channel tab builds without error on every unit', async () => {
  for (const unit of [0, 1, 2]) {
    units()[unit].click();
    await tick();
    for (const tab of tabs()) {
      tab.click();
      await tick(100);
      checkPage(text(tab));
      assert.ok($('#main').children.length > 0, text(tab));
    }
    tabs()[1].click();
    await tick();
    subtab('Advanced').click();
    await tick();
    checkPage('Channel, Advanced');
    subtab('General').click();
    await tick();
  }
});

await step('General holds the strip and EQ; Advanced the limiter, compressor and AD442 FIR', async () => {
  const cards = () => $$('h3').map(text);
  units()[1].click();
  await tick();
  tabs()[1].click();
  await tick();
  $$('.chip')[6].click(); // Out 3
  await tick();
  assert.ok(cards().includes('EQ') && cards().includes('Out 3'), cards().join());
  assert.ok(!cards().includes('Limiter'));
  assert.equal($$('.band-col').length, 13, 'label column + HPF + 10 bands + LPF');
  subtab('Advanced').click();
  await tick();
  assert.ok(subtab('Advanced').classList.contains('current'));
  for (const title of ['Limiter', 'Compressor', 'Mix into this output', 'FIR']) assert.ok(cards().includes(title), title);
  assert.ok(!cards().includes('EQ'));
  $$('.chip')[5].click(); // Out 2: the tab stays
  await tick();
  assert.ok(cards().includes('Limiter'));
  units()[0].click();
  await tick();
  assert.ok(!cards().includes('FIR'), 'AD42 outputs have no FIR');
  subtab('General').click();
  await tick();
});

await step('a live unit shows its connection on the Unit page and a LIVE badge', async () => {
  units()[2].click();
  await tick();
  tabs()[5].click();
  await tick();
  assert.equal(text($('.mock-badge')), 'LIVE');
  assert.ok($$('h3').map(text).includes('Connection'));
  assert.match(text($('.device-page')), /Held back1/);
  $$('.btn').find(b => text(b) === 'Send all').click();
  await tick();
  assert.match(status(), /send_all is not available in the browser preview/);
  units()[0].click();
  await tick();
  assert.equal(text($('.mock-badge')), 'MOCK · browser preview');
  assert.ok(!$$('h3').map(text).includes('Connection'));
});

await step('the EQ of a live unit marks the bands it holds back', async () => {
  units()[2].click();
  await tick();
  tabs()[1].click();
  await tick();
  $$('.chip')[4].click(); // Out 1
  await tick();
  assert.deepEqual($$('.band-head.held').map(text), ['4']);
  assert.equal($('.held-note').hidden, false);
  $$('.chip')[0].click(); // In 1: none held in this fixture
  await tick();
  assert.equal($$('.band-head.held').length, 0);
  assert.equal($('.held-note').hidden, true);
  units()[0].click();
  await tick();
});

await step('standby says whether the outputs are silent: a live unit keeps playing', async () => {
  const banner = () => $$('button.pill.warn').find(b => text(b).startsWith('Standby'));
  for (const [unit, said] of [[2, /in ZeroDSP only: the unit still plays/], [0, /outputs are silent/]]) {
    units()[unit].click();
    await tick();
    $('button.standby').click();
    await tick();
    assert.equal(banner().hidden, false);
    assert.match(text(banner()), said);
    banner().click();
    await tick();
    assert.equal(banner().hidden, true);
  }
});

await step('connecting needs the Tauri app', async () => {
  $$('.icon-btn').find(b => b.attributes.title?.startsWith('Connect')).click();
  await tick();
  const dialog = $('dialog');
  dialog.querySelector('input').value = '10.0.0.9';
  dialog.close('ok');
  await tick();
  assert.match(status(), /connect is not available in the browser preview/);
});

await step('mute toggles, then undo and redo restore it', async () => {
  tabs()[0].click();
  await tick();
  const mute = () => $$('button.tog-mute')[0];
  assert.equal(mute().getAttribute('aria-pressed'), 'false');
  mute().click();
  await tick();
  assert.equal(mute().getAttribute('aria-pressed'), 'true');
  document.body.dispatch('keydown', { key: 'z', ctrlKey: true });
  await tick();
  assert.equal(mute().getAttribute('aria-pressed'), 'false');
  document.body.dispatch('keydown', { key: 'Z', ctrlKey: true, shiftKey: true });
  await tick();
  assert.equal(mute().getAttribute('aria-pressed'), 'true');
});

await step('wheel, typing and double-click on a numeric field', async () => {
  const field = () => $$('.strip')[0].querySelectorAll('.num')[0];
  const input = () => field().querySelector('input');
  field().dispatch('wheel', { deltaY: -1 });
  await tick(500);
  assert.equal(input().value, '+0.10 dB');
  input().dispatch('pointerdown');
  input().dispatch('pointerup');
  assert.equal(document.activeElement, input());
  input().value = '-6.5';
  input().dispatch('input');
  input().dispatch('keydown', { key: 'Enter' });
  await tick(500);
  assert.equal(input().value, '−6.50 dB');
  input().dispatch('dblclick');
  await tick(500);
  assert.equal(input().value, '0.00 dB');
});

await step('dragging a field sweeps the range; Shift is finer', async () => {
  const input = () => $$('.strip')[0].querySelectorAll('.num')[0].querySelector('input');
  input().dispatch('pointerdown', { clientY: 300 });
  input().dispatch('pointermove', { clientY: 250 }); // 50 px of 300 → 10 dB of a 60 dB range
  input().dispatch('pointerup', { clientY: 250 });
  await tick(500);
  assert.equal(input().value, '+10.00 dB');
});

await step('alt+digit switches pages and [ ] walk the channels', async () => {
  document.body.dispatch('keydown', { key: '2', code: 'Digit2', altKey: true });
  await tick();
  assert.ok(tabs()[1].classList.contains('current'));
  const before = text($('.chip.current'));
  document.body.dispatch('keydown', { key: ']' });
  await tick();
  assert.notEqual(text($('.chip.current')), before);
});

await step('ops the preview cannot do report an error instead of failing', async () => {
  tabs()[4].click();
  await tick();
  $$('.btn').find(b => text(b) === 'Store as new…').click();
  await tick();
  const dialog = $('dialog');
  assert.ok(dialog, 'store dialog opens');
  dialog.close('ok');
  await tick();
  assert.match(status(), /needs the Tauri app/);
});

await step('meters are polled and drive the meter widgets', async () => {
  tabs()[0].click();
  await tick(300);
  const level = Number($$('.meter')[1].style.getPropertyValue('--level'));
  assert.ok(level > 0 && level <= 1, `level ${level}`);
  assert.equal(Number($$('.meter')[0].style.getPropertyValue('--level')), 0, 'In 1 is muted: silent');
});

await step('EQ graph draws, and dragging band 7 sets its frequency and gain', async () => {
  $$('.unit-item')[1].click();
  await tick();
  tabs()[1].click();
  await tick();
  $$('.chip')[4].click(); // Out 1: band 7 at 1280 Hz, 0 dB
  await tick(50);
  const drawn = globalThis.canvasCalls.n;
  const canvas = $('div.graph').children[0];
  // 800×300 canvas, plot from x 38 to 786 and y 12 to 278 for +18…−24 dB.
  const x = 38 + (Math.log(1280 / 20) / Math.log(1000)) * 748;
  const y = 12 + (18 / 42) * 266;
  canvas.dispatch('pointerdown', { clientX: x, clientY: y });
  canvas.dispatch('pointermove', { clientX: x + 748 / 30, clientY: y - 38 }); // +1/10 decade, +6 dB
  canvas.dispatch('pointerup');
  await tick(500);
  assert.ok(globalThis.canvasCalls.n > drawn, 'the graph redrew');
  const col = $$('.band-col')[8]; // labels, HPF, bands 1–7
  assert.ok(col.classList.contains('selected'), 'the dragged band is selected');
  const [freq, gain] = col.querySelectorAll('input').map(i => i.value);
  assert.equal(gain, '+6.00 dB');
  assert.equal(freq, '1.611 kHz');
  canvas.dispatch('wheel', { clientX: 38 + (Math.log(1611 / 20) / Math.log(1000)) * 748, clientY: y - 38, deltaY: -1 });
  await tick(500);
  assert.equal(col.querySelectorAll('input')[2].value, '1.1');
});

await step('REW: a pasted filter table fills the PEQ; the PEQ saves as one', async () => {
  const rew = () => $$('select.menu').find(s => s.attributes.title.startsWith('Exchange'));
  const pick = id => {
    rew().value = id;
    rew().dispatch('change');
  };
  pick('paste');
  await tick();
  const area = $('dialog').querySelector('textarea');
  area.value = 'Generic\nNumber\tEnabled\tControl\tType\tFrequency(Hz)\tGain(dB)\tQ\n1\tTrue\tAuto\tPK\t59.50\t-8.10\t2.786\t21.36\t\n2\tTrue\tAuto\tNone\t';
  area.dispatch('paste');
  await tick(50);
  assert.equal($('dialog'), null, 'a valid paste closes the dialog');
  const [freq, gain, q] = $$('.band-col')[2].querySelectorAll('input').map(i => i.value);
  assert.deepEqual([freq, gain, q], ['60 Hz', '−8.10 dB', '2.8']);
  assert.equal(status(), 'Loaded 1 REW filter into Out 1.');
  pick('save');
  await tick();
  assert.equal(status(), 'Saved AD442_Out_1_REW.txt');
  document.body.dispatch('keydown', { key: 'z', ctrlKey: true });
  await tick();
  assert.equal($$('.band-col')[2].querySelectorAll('input')[0].value, '20 Hz', 'one undo step restores the PEQ');
});

await step('crossover graph draws and lists four outputs', async () => {
  tabs()[3].click();
  await tick(50);
  assert.equal($$('.xo-row').length, 5);
});

await step('inputs have no polarity switch; outputs do', async () => {
  tabs()[0].click();
  await tick();
  const strips = $$('.strip');
  assert.equal(strips[0].querySelectorAll('.tog-warn').length, 0);
  assert.equal(strips[4].querySelectorAll('.tog-warn').length, 1);
});

await step('delay unit and Q/BW preferences change the display', async () => {
  tabs()[1].click();
  await tick();
  const pick = (title, value) => {
    const sel = $$('select.pref').find(s => s.attributes.title.startsWith(title));
    sel.value = value;
    sel.dispatch('change');
  };
  pick('Show delays', 'm');
  await tick();
  assert.match($('.row.delay').querySelector('input').value, /^\d+\.\d{3} m$/);
  pick('Show the width', 'BW');
  await tick();
  const q = $$('.band-col')[2].querySelectorAll('input')[2];
  assert.equal(q.value, '1.39 oct', 'Q 1 is 1.39 octaves');
  assert.equal(text($$('.band-col')[0].children[5]), 'BW');
});

await step('the info button hides the window until Back or Esc; no shortcut reaches the hidden pages', async () => {
  units()[0].click();
  await tick();
  tabs()[1].click();
  await tick();
  const muted = () => $$('button.tog-mute')[0].getAttribute('aria-pressed');
  const before = muted();
  const info = $$('button.icon-btn').find(b => b.getAttribute('title')?.startsWith('Info'));
  info.click();
  await tick();
  assert.ok($('#app').hidden);
  const inInfo = () => $('#info').querySelectorAll('button');
  for (const label of ['Quickstart', 'Manual', 'Licenses']) {
    subtab(label).click();
    await tick();
    assert.ok(subtab(label).classList.contains('current'), label);
  }
  assert.equal($('.licenses').innerHTML, NOTICES);
  subtab('Quickstart').click();
  await tick();
  assert.ok($('#info').querySelectorAll('h3').length >= 5, 'the quickstart has its steps');
  subtab('Manual').click();
  await tick();
  const entries = $('nav.doc-contents').querySelectorAll('button');
  const sections = $$('section.doc-section');
  assert.equal(entries.length, sections.length);
  entries.forEach((entry, i) => {
    entry.click();
    assert.ok(sections[i].scrolledIntoView, text(entry));
    assert.equal(text(sections[i].children[0]), text(entry));
  });
  subtab('Licenses').click();
  await tick();
  document.body.dispatch('keydown', { key: 'm' });
  await tick();
  inInfo().find(b => text(b) === 'Back').click();
  await tick();
  assert.ok(!$('#app').hidden);
  assert.equal($('#info'), null);
  assert.equal(muted(), before, 'M did not reach the channel page');
  info.click();
  await tick();
  assert.ok(subtab('Licenses').classList.contains('current'), 'the last tab shown comes back');
  document.body.dispatch('keydown', { key: 'Escape' });
  await tick();
  assert.equal($('#info'), null);
});

await step('no console errors', async () => {
  assert.deepEqual(errors, []);
});

process.exit();
