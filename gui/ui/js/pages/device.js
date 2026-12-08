/** Unit page: identity, power, network and access settings. Presets do not store these. */
import { h, icon } from '../dom.js';
import { button, card, field, num, text, toggle } from '../widgets.js';

export default function device(ctx) {
  return h('div', { class: 'device-page' },
    identityCard(ctx),
    powerCard(ctx),
    networkCard(ctx),
    securityCard(ctx));
}

function identityCard(ctx) {
  const info = (label, read) => {
    const value = h('span', { class: 'info-value' });
    ctx.on(v => {
      value.textContent = read(v.device.info);
    });
    return field(label, value);
  };
  const identify = button('Identify', () => ctx.apply({ op: 'identify' }), { icon: icon('blink'), title: 'Blink the front panel to find this unit in the rack' });
  return card('Unit', { actions: [identify] },
    h('div', { class: 'row' },
      field('Name', text(ctx, '/settings/unit_name', { max: ctx.catalog.name_max })),
      info('Model', i => i.model),
      info('MAC address', i => i.mac),
      info('IP address', i => i.ip),
      info('Firmware', i => i.firmware),
      info('Connection', i => (!i.online ? 'Offline' : i.synced ? 'Online, in sync' : 'Online, syncing'))));
}

function powerCard(ctx) {
  const boot = h('select', { title: 'Preset loaded when the unit powers on' });
  boot.addEventListener('change', () => ctx.set('/settings/power_on_preset', boot.value === '' ? null : Number(boot.value)));
  ctx.on(v => {
    const options = v.presets.flatMap((name, slot) => (name == null ? [] : [h('option', { value: String(slot) }, `${slot + 1} · ${name}`)]));
    boot.replaceChildren(h('option', { value: '' }, 'Last state'), options);
    boot.value = String(v.device.settings.power_on_preset ?? '');
  });
  return card('Power and inputs', {},
    h('div', { class: 'row' },
      toggle(ctx, '/settings/standby', [icon('power', 14), ' Standby'], { variant: 'warn', title: 'Silence every output' }),
      num(ctx, '/settings/auto_standby_min', 'settings.auto_standby_min', {
        label: 'Auto standby',
        hint: v => (v ? `after ${v} min without signal` : 'off'),
      }),
      field('At power-on', boot),
      toggle(ctx, '/settings/aes_failover', 'AES failover', { title: 'Switch to the analog input when the AES signal is lost' })));
}

/**
 * Card whose fields are applied together with one Apply button, for settings that only make
 * sense as a set. `fields` lists `[settings key, label, control]`; a control is an input, a
 * select or a checkbox. `refresh()` runs after every change, e.g. to disable fields that do not apply.
 */
function formCard(ctx, title, fields, { note, refresh = () => {} }) {
  const read = el => (el.type === 'checkbox' ? el.checked : el.value);
  const write = (el, v) => {
    if (el.type === 'checkbox') el.checked = v;
    else el.value = v;
  };
  const apply = button('Apply', null, { cls: 'primary' });
  const revert = button('Revert', null);
  let dirty = false;
  const setDirty = on => {
    dirty = on;
    apply.disabled = !on;
    revert.disabled = !on;
    refresh();
  };
  const load = () => {
    for (const [key, , el] of fields) write(el, ctx.value(`/settings/${key}`));
    setDirty(false);
  };
  for (const [, , el] of fields) {
    el.addEventListener('input', () => setDirty(true));
    el.addEventListener('change', () => setDirty(true));
  }
  apply.addEventListener('click', async () => {
    const changes = fields.map(([key, , el]) => ({ pointer: `/settings/${key}`, value: read(el) }));
    if (await ctx.setMany(changes)) {
      setDirty(false);
      ctx.notify(`${title}: applied. (Mock: nothing was sent.)`);
    }
  });
  revert.addEventListener('click', load);
  ctx.on(() => {
    if (!dirty) load();
  });
  const layout = ([, label, el]) => (el.type === 'checkbox' ? h('label', { class: 'check' }, el, label) : field(label, el));
  return card(title, { actions: [revert, apply] },
    h('div', { class: 'row' }, fields.map(layout)),
    note && h('p', { class: 'hint' }, note));
}

function networkCard(ctx) {
  const mode = h('select', {}, ctx.catalog.network_modes.map(m => h('option', { value: m }, m)));
  const address = () => h('input', { class: 'text', spellcheck: false, autocomplete: 'off' });
  const [ip, netmask, gateway] = [address(), address(), address()];
  return formCard(ctx, 'Network', [
    ['network_mode', 'Mode', mode],
    ['ip', 'IP address', ip],
    ['netmask', 'Netmask', netmask],
    ['gateway', 'Gateway', gateway],
  ], {
    note: 'The address fields apply in Static mode only.',
    refresh: () => {
      for (const el of [ip, netmask, gateway]) el.disabled = mode.value !== 'Static';
    },
  });
}

function securityCard(ctx) {
  const lock = h('input', { type: 'checkbox' });
  const pin = h('input', { class: 'text pin', type: 'password', inputMode: 'numeric', maxLength: 8, placeholder: '4 to 8 digits' });
  const access = h('select', {}, ctx.catalog.access_levels.map(a => h('option', { value: a }, a)));
  return formCard(ctx, 'Access', [
    ['pin_lock', 'Lock with a PIN', lock],
    ['pin', 'PIN', pin],
    ['access', 'Access level', access],
  ], {
    note: 'Mirrors the PIN and access fields of ALLControl. What the unit enforces with them is unknown.',
    refresh: () => {
      pin.disabled = !lock.checked;
      access.disabled = !lock.checked;
    },
  });
}
