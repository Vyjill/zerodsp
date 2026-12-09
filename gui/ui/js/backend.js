/**
 * Bridge to the Rust side.
 *
 * In the Tauri window, `call` is Tauri's `invoke`. In a plain browser (to iterate on the
 * look without building Tauri), a stand-in serves `mock/session.json`, written by
 * `cargo run -p zerodsp-core --example dump_mock`. The stand-in edits values and keeps
 * undo/redo, but does not clamp, follow links, or handle presets, paste or reset.
 */
import { h } from './dom.js';
import { setAt } from './util.js';

const tauri = window.__TAURI__;
export const isTauri = Boolean(tauri?.core?.invoke);

let preview;

/** Resolves to the app's version, or to null in a browser preview or if Tauri refuses. */
export async function appVersion() {
  if (!tauri?.app) return null;
  return tauri.app.getVersion().catch(() => null);
}

/** Calls Rust command `cmd` with `args`. Rejects with the error string on failure. */
export async function call(cmd, args = {}) {
  if (isTauri) return tauri.core.invoke(cmd, args);
  preview ??= await loadPreview();
  return preview(cmd, args);
}

/**
 * Lets the user pick where to save `contents`, suggesting `fileName`. Returns the path, or null if cancelled.
 * The dialog lists files with one of `extensions` (no dots), under the filter name `kind`.
 */
export async function saveTextFile(fileName, contents, { kind = 'Program', extensions = ['json'] } = {}) {
  if (!isTauri) {
    const url = URL.createObjectURL(new Blob([contents], { type: 'text/plain' }));
    h('a', { href: url, download: fileName }).click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return fileName;
  }
  const options = { defaultPath: fileName, filters: [{ name: kind, extensions }] };
  const save = tauri.dialog?.save ?? (o => tauri.core.invoke('plugin:dialog|save', { options: o }));
  const path = await save(options);
  if (!path) return null;
  await tauri.core.invoke('save_text_file', { path, contents });
  return path;
}

/**
 * Lets the user pick one file with one of `extensions` (no dots), under the filter name `kind`.
 * Resolves to `{ name, text() }`, or to null if cancelled. `text()` resolves to the file contents.
 */
export async function pickFile(kind, extensions) {
  if (isTauri) {
    const options = { multiple: false, directory: false, filters: [{ name: kind, extensions }] };
    const open = tauri.dialog?.open ?? (o => tauri.core.invoke('plugin:dialog|open', { options: o }));
    const path = await open(options);
    if (!path) return null;
    return { name: String(path).split(/[\\/]/).pop(), text: () => tauri.core.invoke('read_text_file', { path }) };
  }
  return new Promise(resolve => {
    const input = h('input', { type: 'file', accept: extensions.map(e => `.${e}`).join(',') });
    input.addEventListener('change', () => {
      const file = input.files[0];
      resolve(file ? { name: file.name, text: () => file.text() } : null);
    });
    input.addEventListener('cancel', () => resolve(null));
    input.click();
  });
}

async function loadPreview() {
  const response = await fetch('mock/session.json');
  if (!response.ok) throw 'mock/session.json is missing. Run the dump_mock example, see gui/README.md.';
  const data = await response.json();
  const history = {};
  const t0 = performance.now();
  return async (cmd, { id, op } = {}) => {
    const view = data.views[id];
    switch (cmd) {
      case 'catalog': return data.catalog;
      case 'devices': return data.devices;
      case 'view': return { ...view, message: '' };
      case 'meters': return fakeMeters(view.device, (performance.now() - t0) / 1000);
      case 'export_program':
        return JSON.stringify({ format: 'zerodsp-mock-program', version: 1, model: view.device.info.model, program: view.device.program }, null, 2);
      case 'apply': return applyPreview(view, (history[id] ??= { undo: [], redo: [] }), op);
      default: throw `${cmd} is not available in the browser preview`;
    }
  };
}

function applyPreview(view, history, op) {
  if (op.op === 'set' || op.op === 'set_many') {
    history.undo.push(structuredClone(view.device));
    history.redo.length = 0;
    for (const c of op.op === 'set' ? [op] : op.changes) setAt(view.device, c.pointer, c.value);
  } else if (op.op === 'undo' || op.op === 'redo') {
    const [from, to] = op.op === 'undo' ? [history.undo, history.redo] : [history.redo, history.undo];
    if (from.length) {
      to.push(view.device);
      view.device = from.pop();
    }
  } else {
    throw `“${op.op}” needs the Tauri app: the browser preview only edits values`;
  }
  view.can_undo = history.undo.length > 0;
  view.can_redo = history.redo.length > 0;
  return { ...view, message: '' };
}

function fakeMeters(device, t) {
  const level = (ch, i) => ({
    level_dbu: ch.mute || device.settings.standby ? -120 : -18 + 6 * Math.sin(t * 0.9 + i * 1.7) + 3 * (Math.random() * 2 - 1) + ch.gain_db,
    gr_db: 0,
  });
  return { inputs: device.program.inputs.map(level), outputs: device.program.outputs.map(level) };
}
