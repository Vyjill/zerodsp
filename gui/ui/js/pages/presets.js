/** Presets: the unit's preset memories, and program files on the PC. */
import { call, pickFile, saveTextFile } from '../backend.js';
import { h, icon } from '../dom.js';
import { errorText } from '../util.js';
import { button, card } from '../widgets.js';

export default function presets(ctx) {
  const slots = Array.from({ length: ctx.catalog.preset_slots }, (_, slot) => row(ctx, slot));
  const storeNew = button('Store as new…', () => {
    const slot = ctx.view.presets.findIndex(p => p == null);
    if (slot < 0) ctx.notify('Every preset slot is used. Store over one, or clear one first.', true);
    else store(ctx, slot);
  }, { cls: 'primary', title: 'Store the current program in the first empty slot' });
  return h('div', { class: 'presets' },
    card('Presets on the unit', { actions: [storeNew] },
      h('p', { class: 'hint' }, 'A preset holds the whole program: channels, links and routing. Unit settings are not part of it.'),
      h('div', { class: 'preset-list' }, slots)),
    card('Program files', {},
      h('p', { class: 'hint' }, 'Save the current program to a file on this PC, or load one. Loading replaces the program; undo works.'),
      h('div', { class: 'row tight' },
        button('Save to file…', () => exportProgram(ctx), { icon: icon('save') }),
        button('Load from file…', () => importProgram(ctx), { icon: icon('open') }))));
}

function row(ctx, slot) {
  const name = h('span', { class: 'preset-name' });
  const badges = h('span', { class: 'badges' });
  const recall = button('Recall', () => recallPreset(ctx, slot), { cls: 'primary' });
  const rename = button('Rename', () => renamePreset(ctx, slot));
  const clear = button('Clear', () => clearPreset(ctx, slot));
  const boot = h('button', { class: 'tog', type: 'button', title: 'Load this preset when the unit powers on' }, 'At power-on');
  boot.addEventListener('click', () => {
    const current = ctx.value('/settings/power_on_preset');
    ctx.set('/settings/power_on_preset', current === slot ? null : slot);
  });
  const el = h('div', { class: 'preset-row' },
    h('span', { class: 'preset-slot' }, String(slot + 1)),
    name, badges,
    h('div', { class: 'preset-actions' }, recall, button('Store', () => store(ctx, slot)), rename, clear, boot));
  ctx.on(v => {
    const stored = v.presets[slot];
    const active = v.active_preset === slot;
    const atBoot = v.device.settings.power_on_preset === slot;
    name.textContent = stored ?? 'Empty';
    el.classList.toggle('empty', stored == null);
    el.classList.toggle('active', active);
    for (const b of [recall, rename, clear, boot]) b.disabled = stored == null;
    boot.setAttribute('aria-pressed', String(atBoot));
    badges.replaceChildren(
      active && h('span', { class: `badge ${v.modified ? 'warn' : 'ok'}` }, v.modified ? 'Active, modified' : 'Active'),
      atBoot && h('span', { class: 'badge' }, 'Power-on'));
  });
  return el;
}

async function store(ctx, slot) {
  const old = ctx.view.presets[slot];
  const name = await ctx.ask({
    title: `Store preset ${slot + 1}`,
    body: old ? `This replaces “${old}”.` : 'Name of the new preset:',
    value: old ?? `Preset ${slot + 1}`,
    ok: old ? 'Replace' : 'Store',
    danger: Boolean(old),
    maxLength: ctx.catalog.name_max,
  });
  if (name != null) ctx.apply({ op: 'store_preset', slot, name });
}

async function recallPreset(ctx, slot) {
  const v = ctx.view;
  const unsaved = v.active_preset == null || v.modified;
  if (unsaved && !(await ctx.ask({
    title: `Recall preset ${slot + 1}?`,
    body: `“${v.presets[slot]}” replaces the current program, which is not stored in a preset. Undo (Ctrl+Z) brings it back.`,
    ok: 'Recall',
  }))) return;
  ctx.apply({ op: 'recall_preset', slot });
}

async function renamePreset(ctx, slot) {
  const name = await ctx.ask({ title: `Rename preset ${slot + 1}`, value: ctx.view.presets[slot], ok: 'Rename', maxLength: ctx.catalog.name_max });
  if (name != null) ctx.apply({ op: 'rename_preset', slot, name });
}

async function clearPreset(ctx, slot) {
  const ok = await ctx.ask({
    title: `Clear preset ${slot + 1}?`,
    body: `“${ctx.view.presets[slot]}” is erased from the unit. Undo cannot bring a preset back.`,
    ok: 'Clear',
    danger: true,
  });
  if (ok) ctx.apply({ op: 'clear_preset', slot });
}

async function exportProgram(ctx) {
  try {
    const json = await call('export_program', { id: ctx.id });
    const fileName = `${ctx.view.device.settings.unit_name.replace(/[^\w.-]+/g, '_')}.zerodsp.json`;
    const saved = await saveTextFile(fileName, json);
    if (saved) ctx.notify(`Saved ${saved}`);
  } catch (err) {
    ctx.notify(errorText(err), true);
  }
}

async function importProgram(ctx) {
  try {
    const file = await pickFile('Program', ['json']);
    if (!file) return;
    const json = await file.text();
    if (await ctx.ask({ title: `Load ${file.name}?`, body: 'It replaces the current program. Undo (Ctrl+Z) brings it back.', ok: 'Load' })) {
      ctx.apply({ op: 'import', json });
    }
  } catch (err) {
    ctx.notify(errorText(err), true);
  }
}
