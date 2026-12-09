/** DOM construction helpers. */

const SVG_NS = 'http://www.w3.org/2000/svg';

/**
 * Creates element `tag` with `attrs` and `children`.
 * `class` sets the class name, `style` takes an object (`--name` keys set custom properties),
 * `on<event>` adds a listener.
 * Non-string values go to element properties (value, checked, disabled); other keys become attributes.
 * Attributes and children that are `null`, `undefined` or `false` are skipped.
 */
export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs ?? {})) {
    if (value == null || value === false) continue;
    if (key === 'class') el.className = value;
    else if (key === 'style' && typeof value === 'object') {
      for (const [k, v] of Object.entries(value)) k.startsWith('--') ? el.style.setProperty(k, v) : (el.style[k] = v);
    }
    else if (key.startsWith('on') && typeof value === 'function') el.addEventListener(key.slice(2).toLowerCase(), value);
    else if (typeof value !== 'string' && key in el) el[key] = value;
    else el.setAttribute(key, value === true ? '' : String(value));
  }
  for (const child of children.flat(Infinity)) {
    if (child == null || child === false) continue;
    el.append(child instanceof Node ? child : String(child));
  }
  return el;
}

/** Stroke icons on a 24×24 grid. */
const ICONS = {
  undo: 'M9 14 4 9l5-5M4 9h11a5 5 0 0 1 0 10h-3',
  redo: 'M15 14l5-5-5-5M20 9H9a5 5 0 0 0 0 10h3',
  link: 'M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7',
  copy: 'M9 9h11v11H9zM5 15H4V4h11v1',
  paste: 'M9 3h6v4H9zM7 5H5v16h14V5h-2',
  power: 'M12 3v9M6.3 6.3a8 8 0 1 0 11.4 0',
  blink: 'M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6',
  mixer: 'M6 3v18M12 3v18M18 3v18M3 15h6M9 8h6M15 12h6',
  channel: 'M3 12h3l3-7 4 14 3-7h5',
  routing: 'M4 4h16v16H4zM4 9.3h16M4 14.6h16M9.3 4v16M14.6 4v16',
  crossover: 'M3 6c7 0 8 12 18 12M3 18c10 0 11-12 18-12',
  presets: 'M6 3h12v18l-6-4-6 4z',
  device: 'M3 6h18v12H3zM7 10v4M11 10v4M15 12h3',
  plus: 'M12 5v14M5 12h14',
  search: 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14M21 21l-5-5',
  save: 'M12 3v12M7 10l5 5 5-5M4 21h16',
  open: 'M12 21V9M7 14l5-5 5 5M4 3h16',
  help: 'M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20',
  info: 'M12 16v-5M12 8h.01M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20',
  back: 'M19 12H5M12 19l-7-7 7-7',
};

/** Returns the SVG icon `name` at `size` pixels. It takes the text colour. */
export function icon(name, size = 16) {
  const svg = document.createElementNS(SVG_NS, 'svg');
  for (const [k, v] of Object.entries({ viewBox: '0 0 24 24', width: size, height: size, class: 'icon', 'aria-hidden': 'true' })) {
    svg.setAttribute(k, String(v));
  }
  const path = document.createElementNS(SVG_NS, 'path');
  path.setAttribute('d', ICONS[name]);
  svg.append(path);
  return svg;
}
