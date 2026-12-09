/**
 * User help: the Quickstart and Manual tabs of the Info view, and the shortcut list of the `?` dialog.
 *
 * The text is a list of blocks, `[kind, ...args]`:
 * `['p', text]`, `['h3', text]`, `['warn', text]`, `['ul', items]`, `['ol', items]`, `['table', head, rows]`.
 * In any text, `**x**` is bold and `` `x` `` a key or a value to type.
 *
 * It names the pages' buttons: keep it in step with them. What reaches a unit is in gui/README.md, "What reaches the unit".
 */
import { h } from './dom.js';

/** Keyboard and pointer shortcuts: the `?` dialog and the Manual show them. */
export const SHORTCUTS = [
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
  ['Esc', 'Close this Info view'],
];

const DOCS_URL = 'https://vyjill.github.io/zerodsp/';

const QUICKSTART = [
  ['p', 'ZeroDSP controls ADMARK AD42 and AD442 amplifiers over the network, in place of ALLControl. These five steps take you to a first change. The Manual tab has the details.'],
  ['warn', '**Unfinished.** ZeroDSP has not driven a real unit yet. Only gain, delay, mute, polarity, links 1/2 and the EQ reach a unit. Switch the amplifiers off before you connect one.'],
  ['h3', '1. Try it without a unit'],
  ['ul', [
    'The two units on the left are mock units, shaped like an AD42 and an AD442.',
    'Nothing you change on them leaves ZeroDSP. The status bar says **MOCK**.',
  ]],
  ['h3', '2. Connect to a unit'],
  ['ol', [
    'Switch the amplifiers off, or disconnect the speakers.',
    'Close ALLControl. ZeroDSP does not see the changes another program makes.',
    'Wire this computer to the units’ network. ALLControl shows each unit’s address.',
    'Click **+** next to Units. Type the address, pick the model, click **Connect**.',
  ]],
  ['p', 'The status bar now says **LIVE**, and the top bar **Online**.'],
  ['h3', '3. Make the unit match ZeroDSP'],
  ['ul', [
    'ZeroDSP cannot read a unit’s settings. It starts from defaults and sends only what you change.',
    'Until both match, what you see may differ from what the unit does.',
    'Set your values, or load a program file. Then click **Send all** on the Unit page.',
  ]],
  ['warn', '**Send all** overwrites the gain, delay, mute, polarity, links and EQ of the unit. Amplifiers off.'],
  ['h3', '4. Change a value'],
  ['ul', [
    '**Overview** shows every channel. Click a channel’s name to open its page.',
    'Drag a value, scroll on it, or click it and type: `-6`, `1.2k`.',
    'Double-click a value to restore its default.',
    '`Ctrl+Z` undoes. Undo sends the old value back to the unit.',
  ]],
  ['h3', '5. Save your work'],
  ['ul', [
    'ZeroDSP forgets everything when it closes: programs, presets and connections.',
    'On the **Presets** page, **Save to file…** writes the program. **Load from file…** brings it back.',
  ]],
  ['p', 'Press `?` for the keyboard shortcuts.'],
];

/** Manual sections: title, then blocks. The contents list follows this order. */
const MANUAL = [
  ['What reaches the unit',
    ['table', ['Change', 'Reaches a live unit'], [
      ['Gain, delay, mute, polarity, links 1/2, EQ bands', 'Yes, as you make it'],
      ['Among them, those ALLControl was never seen sending: input EQ, output EQ bands 3 to 9, input mute, gain and delay of inputs 3 and 4', 'Only with **Send frames never seen in a capture** on. Otherwise held back.'],
      ['Names, source, HPF, LPF, limiter, compressor, routing, FIR, links 3/4', 'No: kept in ZeroDSP'],
      ['Standby, Identify, unit settings, network, access', 'No: kept in ZeroDSP'],
      ['Presets', 'No: they live in ZeroDSP. Recalling one sends what it changes.'],
    ]],
    ['warn', '**Standby does not silence a live unit.** It only changes what ZeroDSP shows.'],
    ['ul', [
      'The status bar says when a change is kept in ZeroDSP.',
      'Undo, redo, paste, reset, load and recall send what they change, like any edit.',
      'The meters of a live unit stay still: ZeroDSP cannot read them yet. On a mock unit, they show a simulated signal.',
    ]],
  ],
  ['Find your way around',
    ['table', ['Area', 'Shows'], [
      ['Top bar', 'The unit’s name, model, address and link state. The active preset. Undo, redo, Identify, Standby, and this Info view.'],
      ['Units, on the left', 'Mock and connected units. Dot: green online, yellow in standby, red offline. **+** connects to a unit.'],
      ['Page tabs', 'The six pages below. `Alt+1` to `Alt+6`.'],
      ['Status bar', '**MOCK** or **LIVE**, the last message, the channel clipboard, the shortcuts.'],
    ]],
    ['table', ['Page', 'Use it to'], [
      ['Overview', 'See all 8 channels: level, fader, mute, polarity, delay, EQ curve, links. Click a name or a curve to open the channel.'],
      ['Channel', 'Edit one channel. **General**: name, source, gain, delay, mute, polarity, link, EQ, HPF, LPF. **Advanced**: limiter, compressor, mix, FIR.'],
      ['Routing', 'Choose which inputs feed each output, and at what level.'],
      ['Crossover', 'Set every output’s HPF and LPF on one graph.'],
      ['Presets', 'Store and recall presets. Save and load program files.'],
      ['Unit', 'Connection, unit name, standby, power-on preset, network, access.'],
    ]],
  ],
  ['Change a value',
    ['table', ['Do', 'Result'], [
      ['Drag', 'Sweeps the value. `Shift`: 10× finer. `Ctrl`: 10× coarser.'],
      ['Scroll, or the arrow keys', 'One step'],
      ['Click, then type', 'Sets it exactly: `-6`, `1.2k` for 1200 Hz, `2.5 m` for a delay. Enter applies, Esc cancels.'],
      ['Double-click', 'Restores the default'],
    ]],
    ['ul', [
      'A value out of range is clamped. Hover over a value to see its range and default.',
      '“Range not verified on a unit” in a tooltip: the range comes from ALLControl’s manual, not from a unit.',
      'Delays show in ms, m or ft, and EQ width as Q or BW. Pick in the menu next to them. ZeroDSP remembers the choice.',
      'Each change is one undo step. A drag counts as one.',
    ]],
  ],
  ['Shape the EQ',
    ['ul', [
      'The Channel page shows the EQ as a graph and a table: 10 bands, HPF and LPF.',
      'On the graph, drag a point: frequency and gain. Scroll on it: Q. Double-click: 0 dB.',
      '**On** switches a band. The type menu picks its shape.',
      'A yellow dot marks a band held back: see What reaches the unit.',
      'The curves are textbook shapes, not measurements of the unit.',
    ]],
  ],
  ['Link a pair of channels',
    ['ul', [
      'The link button between two channels couples In 1/2, In 3/4, Out 1/2 or Out 3/4.',
      'Linking copies the first channel onto the second. `Ctrl+Z` restores the second.',
      'Then an edit to one applies to both. Name and mute stay separate, and so do the source of inputs and the routing of outputs.',
      'Only links 1/2 reach a unit.',
    ]],
  ],
  ['Copy, paste and reset a channel',
    ['ul', [
      '**Copy**, or `Ctrl+C`, takes the whole channel. **Paste**, or `Ctrl+V`, puts it on the channel shown.',
      'Paste keeps the target’s name, mute, source and routing.',
      '**Reset…** restores one block to its defaults: the whole channel, PEQ, HPF, LPF, limiter, compressor, routing or FIR.',
      'Undo works for both.',
    ]],
  ],
  ['Use filters from REW',
    ['ul', [
      'The EQ card’s **REW…** menu exchanges the PEQ with Room EQ Wizard.',
      '**Paste filters…**: copy the filter table in REW, then paste it here. **Load file…** reads a saved table. **Save file…** writes one.',
      'Filter 1 goes to band 1, and so on. Bands left over turn flat.',
      'Values are rounded to the PEQ steps and clamped to range. The status bar names the clamped ones.',
      'Refused, nothing changes: more than 10 filters, or a type the PEQ lacks.',
    ]],
    ['table', ['REW type', 'PEQ band'], [
      ['PK, Modal', 'Bell'],
      ['LSC, HSC', 'Low Shelf, High Shelf'],
      ['NO, AP, BP', 'Notch, AllPass, Band Pass'],
      ['HP, LP, HPQ, LPQ', 'High Pass, Low Pass'],
    ]],
  ],
  ['Route inputs to outputs',
    ['ul', [
      'On **Routing**, click a cell to route an input to an output. Drag, scroll or type its level.',
      '**1 → 1** routes each input to the output with its number. **All → all** routes every input everywhere. **Clear** routes nothing.',
      'The Advanced tab of an output shows the same mix, as **Mix into this output**.',
      'Routing does not reach a unit yet.',
    ]],
  ],
  ['Set a crossover',
    ['ul', [
      '**Crossover** shows every output’s HPF and LPF on one graph, with their settings in a table.',
      'Drag an H or L point to move a filter.',
      '**With PEQ and gain** shows the whole response of each output.',
      'HPF and LPF do not reach a unit yet.',
    ]],
  ],
  ['Use presets and program files',
    ['ul', [
      'A preset holds the whole program: channels, links and routing. Unit settings are not part of it.',
      '**Store as new…** fills the first empty slot. **Store** replaces a slot. **Recall** loads one.',
      'The top bar names the active preset. It adds **modified** after a change.',
      '**At power-on** marks the preset the unit should start on. It does not reach the unit.',
      'Presets live in ZeroDSP, not on the unit, and are lost when it closes.',
      '**Save to file…** writes the program as a `.json` file. **Load from file…** replaces the program. Undo works.',
      'Clearing a preset cannot be undone.',
    ]],
  ],
  ['Connect to a unit',
    ['ul', [
      'The address is an IP address, a host name, or `host:port`. The port is 50675 unless you name one.',
      'The search button lists the mock units only. ZeroDSP does not find units on the network yet.',
      'ZeroDSP sends one change at a time and waits for the answer. While idle, it polls the unit. After a failure, it reconnects on its own.',
      '**Disconnect**, on the Unit page, removes the unit from the list.',
      'Each address is one unit: `127.0.0.1` and `localhost` make two.',
      'macOS asks for local network access at the first connection. Without it, no unit is reachable.',
    ]],
    ['table', ['Connection card', 'Means'], [
      ['State', 'Online or Offline, with the last error'],
      ['Waiting', 'Changes not sent yet'],
      ['Answered', 'Changes the unit answered'],
      ['No reply', 'Changes the unit did not answer in time. It may or may not have applied them.'],
      ['Held back', 'Changes never seen in a capture, not sent'],
    ]],
    ['warn', '**Send frames never seen in a capture** sends frames built from the decoded protocol that ALLControl was never seen sending. Leave it off on a real unit, unless you test them with the amplifiers off.'],
  ],
  ['Unit settings',
    ['ul', [
      'The Unit page holds the name, standby, auto standby, power-on preset, AES failover, network and access.',
      'None of them reaches a unit yet.',
      'Network and access change as a set: **Apply** or **Revert**.',
      '**Identify** should blink the unit’s front panel. It is not sent yet.',
    ]],
  ],
  ['Keyboard shortcuts',
    ['table', ['Keys', 'Do'], SHORTCUTS.map(([keys, what]) => [`\`${keys}\``, what])],
  ],
  ['Troubleshoot',
    ['table', ['You see', 'It means'], [
      ['**Offline** in the top bar', 'No answer from the unit. Check the cable, the address, and that this computer is on the units’ network. ZeroDSP keeps retrying.'],
      ['**Online · syncing**', 'Changes are waiting to be sent.'],
      ['A yellow dot on an EQ band', 'The band is held back: see What reaches the unit.'],
      ['“Kept in the GUI” in the status bar', 'No command is known for that setting yet.'],
      ['**No reply** grows', 'The unit ignores some changes. Check the unit with ALLControl.'],
      ['Meters stay still', 'Normal on a live unit: ZeroDSP cannot read them yet.'],
      ['A value jumps back', 'It was out of range and was clamped.'],
      ['The same unit twice in the list', 'It was added under two addresses.'],
      ['Nothing left after a restart', 'Normal: save a program file before closing.'],
    ]],
  ],
  ['About ZeroDSP',
    ['ul', [
      'Free software under MIT-0. The Licenses tab lists the code built into it.',
      'An independent project, not affiliated with or endorsed by ADMARK or AllDSP. ALLControl belongs to its owners.',
      `Documentation, protocol and source: ${DOCS_URL}`,
    ]],
  ],
];

/** Returns the Quickstart's nodes. */
export function quickstart() {
  return [h('h2', {}, 'Quickstart'), QUICKSTART.map(block)];
}

/** Returns the Manual's nodes: a contents list whose entries scroll to their section, then the sections. */
export function manual() {
  const sections = MANUAL.map(([title, ...blocks]) => h('section', { class: 'doc-section' }, h('h3', {}, title), blocks.map(block)));
  const contents = h('nav', { class: 'doc-contents' }, MANUAL.map(([title], i) => h('button', {
    class: 'link',
    type: 'button',
    onclick: () => sections[i].scrollIntoView({ block: 'start' }),
  }, title)));
  return [h('h2', {}, 'Manual'), h('p', {}, 'For the person at the unit. Each section answers one task.'), contents, sections];
}

/** Returns the node of block `[kind, a, b]`. Throws on an unknown kind. */
function block([kind, a, b]) {
  switch (kind) {
    case 'p': return h('p', {}, inline(a));
    case 'h3': return h('h3', {}, inline(a));
    case 'warn': return h('p', { class: 'doc-warn' }, inline(a));
    case 'ul':
    case 'ol': return h(kind, {}, a.map(item => h('li', {}, inline(item))));
    case 'table': return h('table', { class: 'doc-table' },
      h('thead', {}, h('tr', {}, a.map(cell => h('th', {}, inline(cell))))),
      h('tbody', {}, b.map(row => h('tr', {}, row.map(cell => h('td', {}, inline(cell)))))));
    default: throw new Error(`unknown help block ${kind}`);
  }
}

/** Returns the nodes of `text`: `**x**` in bold, `` `x` `` as a key or a value to type. */
function inline(text) {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/).filter(Boolean).map(part => {
    if (part.startsWith('**')) return h('strong', {}, part.slice(2, -2));
    if (part.startsWith('`')) return h('kbd', {}, part.slice(1, -1));
    return part;
  });
}
