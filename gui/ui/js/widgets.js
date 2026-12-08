/**
 * Controls bound to a value of the unit, addressed by a JSON pointer such as
 * `/program/outputs/0/gain_db`. Each control reads the value from the current view
 * and sends edits through `ctx.set`. See app.js for `ctx`.
 */
import { h } from './dom.js';
import { clamp, delayDisplay, delayHint, fmtValue, parseNumber, quantize, scrubValue, stepValue } from './util.js';

/** How long a control ignores model updates after a local edit, so replies in flight don't make it jump back. */
const HOLD_MS = 400;
/** Drag distance that sweeps a whole range. */
const SCRUB_PX = 300;
/** Drag distance before a press on a field counts as a drag rather than a click. */
const DRAG_START_PX = 3;
const FADER_THUMB_PX = 14;
const METER_MIN = -60;
const METER_MAX = 24;
const PEAK_HOLD_MS = 1500;

/** Returns the step multiplier of event `e`: Shift is 10× finer, Ctrl 10× coarser. */
const multiplier = e => (e.shiftKey ? 0.1 : 1) * (e.ctrlKey || e.metaKey ? 10 : 1);

/** Returns +1 for a wheel turned away from the user, −1 towards. Shift+wheel may arrive as deltaX. */
const wheelDir = e => -Math.sign(e.deltaY || e.deltaX);

/** Returns the tooltip of `range`: its limits, default and whether they were checked on a unit. */
export function rangeTitle(range) {
  const f = v => fmtValue(v, range);
  const note = range.verified ? '' : '\nRange not verified on a unit.';
  return `${f(range.min)} to ${f(range.max)}, default ${f(range.default)}.\nDrag, scroll or type. Double-click: default.${note}`;
}

/**
 * Keeps a control in step with the model value that `read()` returns; `render(v)` shows a value.
 * Returns `edit(v)`, which shows `v` at once and sends it with `send(v)`.
 * Model updates are ignored while `edit.busy(true)` is set and for HOLD_MS after the last edit;
 * the control then re-reads the model, so a rejected edit does not linger on screen.
 */
function bind(ctx, read, send, render) {
  let until = 0;
  let busy = false;
  let timer;
  const sync = () => {
    if (!busy && performance.now() >= until) render(read());
  };
  const hold = () => {
    until = performance.now() + HOLD_MS;
    clearTimeout(timer);
    timer = setTimeout(sync, HOLD_MS + 20);
  };
  const edit = v => {
    render(v);
    send(v);
    hold();
  };
  edit.busy = on => {
    busy = on;
    if (!on) hold();
  };
  ctx.on(sync);
  sync();
  return edit;
}

/**
 * Numeric field for the value at `pointer`, limited to the catalog range `key`.
 * - Drag up or down: the whole range spans 300 px. Wheel or arrow keys: one step.
 * - Click, then type: "-6", "1.2k". Enter or leaving the field applies; Escape cancels.
 * - Double-click: back to the default.
 * Shift makes moves 10× finer, Ctrl 10× coarser. Frequencies move on a log scale.
 * If `sign`, positive values show a "+". If `hint` is given, `hint(v)` is shown under the field.
 * If `display` is given, its `format(v)` and `parse(text)` replace the default text, e.g. to show
 * a delay in metres; drags and steps still work on the model value.
 * If `disabled()` returns true, the field is greyed out and ignores input.
 */
export function num(ctx, pointer, key, { label, sign = false, hint, display, disabled } = {}) {
  const range = ctx.range(key);
  const input = h('input', { class: 'num-input', spellcheck: false, autocomplete: 'off', 'aria-label': label ?? pointer });
  const hintEl = hint && h('span', { class: 'num-hint' });
  const el = h('div', { class: 'num', title: rangeTitle(range) }, label && h('span', { class: 'num-label' }, label), input, hintEl);
  const fmt = v => (display ? display.format(v) : fmtValue(v, range, { sign }));
  let value;
  let typed = false;
  let cancelled = false;

  const edit = bind(ctx, () => ctx.value(pointer), v => ctx.set(pointer, v), v => {
    value = v;
    if (document.activeElement !== input) input.value = fmt(v);
    if (hintEl) hintEl.textContent = hint(v);
  });
  const change = v => {
    const q = quantize(v, range);
    if (q !== value) edit(q);
  };
  const step = (dir, e) => {
    const next = quantize(stepValue(value, dir * multiplier(e), range), range);
    change(next !== value ? next : value + dir * 10 ** -range.decimals);
  };

  if (disabled) {
    ctx.on(() => {
      const off = disabled();
      input.disabled = off;
      el.classList.toggle('off', off);
    });
  }

  input.addEventListener('pointerdown', e => {
    if (e.button !== 0 || input.disabled || document.activeElement === input) return;
    e.preventDefault();
    input.setPointerCapture(e.pointerId);
    const v0 = value;
    const y0 = e.clientY;
    let lastY = y0;
    let fraction = 0;
    let moved = false;
    const move = ev => {
      if (!moved && Math.abs(ev.clientY - y0) < DRAG_START_PX) return;
      if (!moved) {
        moved = true;
        edit.busy(true);
        el.classList.add('scrubbing');
      }
      fraction += ((lastY - ev.clientY) / SCRUB_PX) * multiplier(ev);
      lastY = ev.clientY;
      change(scrubValue(v0, fraction, range));
    };
    const up = () => {
      input.removeEventListener('pointermove', move);
      input.removeEventListener('pointerup', up);
      input.removeEventListener('pointercancel', up);
      el.classList.remove('scrubbing');
      if (moved) edit.busy(false);
      else {
        input.focus();
        input.select();
      }
    };
    input.addEventListener('pointermove', move);
    input.addEventListener('pointerup', up);
    input.addEventListener('pointercancel', up);
  });
  el.addEventListener('wheel', e => {
    if (input.disabled) return;
    e.preventDefault();
    step(wheelDir(e), e);
    if (document.activeElement === input) input.value = fmt(value);
  }, { passive: false });
  input.addEventListener('focus', () => {
    typed = false;
    cancelled = false;
  });
  input.addEventListener('input', () => {
    typed = true;
  });
  input.addEventListener('keydown', e => {
    if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
      e.preventDefault();
      step(e.key === 'ArrowUp' ? 1 : -1, e);
      input.value = fmt(value);
      input.select();
      typed = false;
    } else if (e.key === 'Enter') input.blur();
    else if (e.key === 'Escape') {
      cancelled = true;
      input.blur();
    }
  });
  input.addEventListener('blur', () => {
    if (typed && !cancelled) {
      const v = display ? display.parse(input.value) : parseNumber(input.value, range);
      if (!Number.isNaN(v)) change(v);
    }
    input.value = fmt(value);
  });
  input.addEventListener('dblclick', e => {
    if (input.disabled) return;
    e.preventDefault();
    typed = false;
    change(range.default);
    input.blur();
  });
  return el;
}

/** Delay field for the value at `pointer`, shown in the unit chosen in `ctx.ui.delayUnit`. */
export function delay(ctx, pointer, { label } = {}) {
  const unit = ctx.ui.delayUnit;
  return num(ctx, pointer, 'channel.delay_ms', { label, display: delayDisplay(unit), hint: unit === 'ms' ? delayHint : undefined });
}

/** Drop-down for the display preference `ctx.ui[key]`, one entry per `options`. A change rebuilds the page. */
export function preference(ctx, key, options, { title } = {}) {
  const sel = h('select', { class: 'pref', title }, options.map(o => h('option', { value: o }, o)));
  sel.value = ctx.ui[key];
  sel.addEventListener('change', () => {
    ctx.ui[key] = sel.value;
    ctx.go(ctx.ui.page);
  });
  return sel;
}

/**
 * Vertical fader for the value at `pointer` in range `key`.
 * Dragging moves it with the pointer (Shift: fine). The wheel moves 10 steps (Shift: 1).
 * Arrow keys work when it has focus. Double-click: back to the default.
 */
export function fader(ctx, pointer, key) {
  const range = ctx.range(key);
  const thumb = h('div', { class: 'fader-thumb' });
  const zero = h('div', { class: 'fader-zero' });
  const el = h('div', { class: 'fader', tabIndex: 0, role: 'slider', title: rangeTitle(range) }, h('div', { class: 'fader-track' }), zero, thumb);
  const pos = v => (range.max - v) / (range.max - range.min);
  zero.style.setProperty('--p', pos(clamp(0, range.min, range.max)));
  let value;
  const edit = bind(ctx, () => ctx.value(pointer), v => ctx.set(pointer, v), v => {
    value = v;
    thumb.style.setProperty('--p', pos(v));
    el.setAttribute('aria-valuenow', String(v));
    el.setAttribute('aria-valuetext', fmtValue(v, range));
  });
  const change = v => {
    const q = quantize(v, range);
    if (q !== value) edit(q);
  };
  const nudge = (dir, e) => change(value + dir * range.step * (e.shiftKey ? 1 : 10));

  el.addEventListener('pointerdown', e => {
    if (e.button !== 0) return;
    e.preventDefault();
    el.focus();
    el.setPointerCapture(e.pointerId);
    edit.busy(true);
    let v = value;
    let lastY = e.clientY;
    const travel = Math.max(1, el.clientHeight - FADER_THUMB_PX);
    const move = ev => {
      const k = ev.shiftKey ? 0.1 : 1;
      v = clamp(v + ((lastY - ev.clientY) / travel) * (range.max - range.min) * k, range.min, range.max);
      lastY = ev.clientY;
      change(v);
    };
    const up = () => {
      el.removeEventListener('pointermove', move);
      el.removeEventListener('pointerup', up);
      el.removeEventListener('pointercancel', up);
      edit.busy(false);
    };
    el.addEventListener('pointermove', move);
    el.addEventListener('pointerup', up);
    el.addEventListener('pointercancel', up);
  });
  el.addEventListener('wheel', e => {
    e.preventDefault();
    nudge(wheelDir(e), e);
  }, { passive: false });
  el.addEventListener('keydown', e => {
    if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return;
    e.preventDefault();
    nudge(e.key === 'ArrowUp' ? 1 : -1, e);
  });
  el.addEventListener('dblclick', () => change(range.default));
  return el;
}

/**
 * Level meter from −60 to +24 dBu with a peak line held 1.5 s and a red gain-reduction bar.
 * If `horizontal`, it fills from left to right. Returns `{ el, set(level) }`, `level` as sent by `meters`.
 */
export function meter({ horizontal = false } = {}) {
  const el = h('div', { class: `meter${horizontal ? ' horizontal' : ''}`, title: 'Level, −60 to +24 dBu. Red: gain reduction.' },
    h('div', { class: 'meter-fill' }), h('div', { class: 'meter-peak' }), h('div', { class: 'meter-gr' }));
  const pos = db => clamp((db - METER_MIN) / (METER_MAX - METER_MIN), 0, 1);
  let held = -Infinity;
  let heldAt = 0;
  return {
    el,
    set({ level_dbu, gr_db }) {
      const now = performance.now();
      if (level_dbu >= held || now - heldAt > PEAK_HOLD_MS) [held, heldAt] = [level_dbu, now];
      el.style.setProperty('--level', pos(level_dbu));
      el.style.setProperty('--peak', pos(held));
      el.style.setProperty('--gr', clamp(gr_db / 24, 0, 1));
      el.classList.toggle('hot', held > 18);
    },
  };
}

/**
 * Button bound to the boolean at `pointer`; a click flips it. It shows "pressed" when the value is
 * true, or false if `invert`. `variant` sets the pressed colour: 'on' accent, 'mute' red, 'warn' amber.
 */
export function toggle(ctx, pointer, label, { variant = 'on', title, invert = false } = {}) {
  const btn = h('button', { class: `tog tog-${variant}`, type: 'button', title }, label);
  btn.addEventListener('click', () => ctx.set(pointer, !ctx.value(pointer)));
  const sync = () => btn.setAttribute('aria-pressed', String(Boolean(ctx.value(pointer)) !== invert));
  ctx.on(sync);
  sync();
  return btn;
}

/**
 * Drop-down for the value at `pointer`, one entry per item of `options`.
 * `format(o)` gives the text shown; `parse(s)` turns the chosen entry back into a model value.
 */
export function select(ctx, pointer, options, { title, format = String, parse = s => s } = {}) {
  const sel = h('select', { title }, options.map(o => h('option', { value: String(o), title: String(o) }, format(o))));
  sel.addEventListener('change', () => ctx.set(pointer, parse(sel.value)));
  const sync = () => {
    sel.value = String(ctx.value(pointer));
  };
  ctx.on(sync);
  sync();
  return sel;
}

/** Text field for the string at `pointer`. Applies on Enter or when it loses focus; Escape cancels. */
export function text(ctx, pointer, { max, placeholder } = {}) {
  const input = h('input', { class: 'text', maxLength: max, placeholder, spellcheck: false, autocomplete: 'off' });
  const sync = () => {
    if (document.activeElement !== input) input.value = ctx.value(pointer) ?? '';
  };
  input.addEventListener('change', () => ctx.set(pointer, input.value));
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter') input.blur();
    if (e.key === 'Escape') {
      input.value = ctx.value(pointer) ?? '';
      input.blur();
    }
  });
  ctx.on(sync);
  sync();
  return input;
}

/** Returns `control` with a caption above it. */
export const field = (label, control) => h('label', { class: 'field' }, h('span', { class: 'field-label' }, label), control);

/** Returns a titled panel holding `body`. `actions` sit at the right of the title; `cls` adds classes. */
export const card = (title, { actions = [], cls = '' } = {}, ...body) =>
  h('section', { class: `card ${cls}` },
    h('header', { class: 'card-head' }, h('h3', {}, title), h('div', { class: 'card-actions' }, actions)),
    h('div', { class: 'card-body' }, body));

/** Returns a plain button that runs `onClick`. `icon` is an element placed before the label. */
export const button = (label, onClick, { title, icon, cls = '' } = {}) =>
  h('button', { class: `btn ${cls}`, type: 'button', title, onclick: onClick }, icon, label);

/**
 * Drop-down used as a menu: it shows `placeholder`, and picking item `[id, label]` of `items` runs `onPick(id)`.
 * It then shows `placeholder` again, so the same item can be picked twice in a row.
 */
export function menu(placeholder, items, onPick, { title } = {}) {
  const sel = h('select', { class: 'menu', title },
    h('option', { value: '', hidden: true }, placeholder),
    items.map(([id, label]) => h('option', { value: id }, label)));
  sel.addEventListener('change', () => {
    const id = sel.value;
    sel.value = '';
    if (id) onPick(id);
  });
  return sel;
}

/**
 * Shows a modal dialog with a text area to paste into. Resolves to `parse(text)`, or to null on Cancel or Escape.
 * A paste that `parse` accepts closes the dialog at once. If `parse` throws, its message is shown and the dialog stays.
 */
export function askPaste({ title, body, parse, ok = 'Apply' }) {
  return new Promise(resolve => {
    const area = h('textarea', { class: 'text paste', rows: 10, spellcheck: false, autocomplete: 'off', wrap: 'off' });
    const error = h('p', { class: 'ask-error' });
    const cancel = h('button', { class: 'btn', type: 'button' }, 'Cancel');
    const apply = h('button', { class: 'btn primary', type: 'button' }, ok);
    const dialog = h('dialog', { class: 'ask wide' },
      h('h3', {}, title),
      body && h('p', {}, body),
      area,
      error,
      h('div', { class: 'ask-buttons' }, cancel, apply));
    let result = null;
    const submit = () => {
      try {
        result = parse(area.value);
        dialog.close('ok');
      } catch (err) {
        error.textContent = err?.message ?? String(err);
      }
    };
    area.addEventListener('paste', () => setTimeout(submit));
    apply.addEventListener('click', submit);
    cancel.addEventListener('click', () => dialog.close(''));
    dialog.addEventListener('close', () => {
      resolve(dialog.returnValue === 'ok' ? result : null);
      dialog.remove();
    });
    document.body.append(dialog);
    dialog.showModal();
    area.focus();
  });
}

/**
 * Shows a modal dialog. Resolves to true on OK, or to the typed text if `value` is given (a text
 * field starts with it); resolves to null on Cancel or Escape. `danger` paints OK red.
 */
export function ask({ title, body, value, ok = 'OK', danger = false, maxLength }) {
  return new Promise(resolve => {
    const input = value != null && h('input', { class: 'text', value, maxLength, spellcheck: false, autocomplete: 'off' });
    const cancel = h('button', { class: 'btn', type: 'button' }, 'Cancel');
    const dialog = h('dialog', { class: 'ask' },
      h('form', { method: 'dialog' },
        h('h3', {}, title),
        body && h('p', {}, body),
        input,
        h('div', { class: 'ask-buttons' }, cancel, h('button', { class: `btn ${danger ? 'danger' : 'primary'}`, value: 'ok' }, ok))));
    cancel.addEventListener('click', () => dialog.close(''));
    dialog.addEventListener('close', () => {
      resolve(dialog.returnValue === 'ok' ? (input ? input.value : true) : null);
      dialog.remove();
    });
    document.body.append(dialog);
    dialog.showModal();
    if (input) input.select();
  });
}
