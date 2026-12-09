/**
 * Info view: quickstart, manual, and the licenses of the code built into the app.
 *
 * It replaces the whole window until Back or Esc. The licenses come from `licenses.html`:
 * `make -C gui licenses` generates it from Cargo.lock, and Tauri embeds it at compile time.
 */
import { appVersion, isTauri } from './backend.js';
import { h, icon } from './dom.js';

const TABS = [['quickstart', 'Quickstart'], ['manual', 'Manual'], ['licenses', 'Licenses']];
const CONTENT = { quickstart, manual, licenses };

/** Tab shown when the view opens: the last one picked. */
let shown = 'quickstart';
let notices = null;

/** Builds the info view on the last tab shown. `onBack` closes it. */
export function buildInfo(onBack) {
  const strip = h('div', { class: 'subtabs', role: 'tablist' });
  const body = h('div', { class: 'info-body' });
  const show = id => {
    shown = id;
    strip.replaceChildren(...TABS.map(([tab, label]) => h('button', {
      class: `subtab${tab === id ? ' current' : ''}`,
      type: 'button',
      role: 'tab',
      'aria-selected': String(tab === id),
      onclick: () => show(tab),
    }, label)));
    body.replaceChildren(CONTENT[id]());
    body.scrollTop = 0;
  };
  const version = h('span', { class: 'dim' });
  appVersion().then(v => {
    version.textContent = v ? `v${v}` : isTauri ? '' : 'browser preview';
  });
  show(shown);
  return h('div', { id: 'info' },
    h('header', { class: 'info-top' },
      h('button', { class: 'btn', type: 'button', title: 'Back to the units (Esc)', onclick: onBack }, icon('back'), 'Back'),
      h('div', { class: 'brand' }, 'ZeroDSP'),
      version),
    strip,
    body);
}

const doc = (...children) => h('article', { class: 'doc' }, ...children);

function quickstart() {
  return doc(h('h2', {}, 'Quickstart'), h('p', { class: 'dim' }, 'Not written yet.'));
}

function manual() {
  return doc(h('h2', {}, 'Manual'), h('p', { class: 'dim' }, 'Not written yet.'));
}

function licenses() {
  const list = h('div', { class: 'licenses' }, h('p', { class: 'dim' }, 'Loading…'));
  loadNotices().then(html => {
    if (html == null) {
      list.replaceChildren(h('p', { class: 'dim' },
        'This build carries no notices. The build generates them: make -C gui licenses, which needs cargo-about.'));
      return;
    }
    // Generated at build time from the crates' license files, every text escaped: no remote or user content.
    list.innerHTML = html;
  });
  return doc(
    h('h2', {}, 'Licenses'),
    h('p', {}, 'ZeroDSP is MIT-0: use it as you like, no attribution required.'),
    h('p', {}, 'It is built from the open-source crates below. Their licenses ask for their text to ship with the app.'),
    h('p', {}, 'The source of each crate is on crates.io, under the name and version listed.'),
    list);
}

/** Resolves to the HTML of the notices, or to null if this build has none. Fetched once. */
function loadNotices() {
  notices ??= fetch('licenses.html').then(r => (r.ok ? r.text() : null)).catch(() => null);
  return notices;
}
