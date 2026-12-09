// Minimal DOM stand-in: enough for the GUI's builders, updaters and a few events. Not a browser.
const PROPS = { width: 0, height: 0, maxLength: -1, tabIndex: -1, hidden: false, disabled: false, checked: false, inputMode: '', open: false, scrollTop: 0, returnValue: '' };

class FakeNode {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.attributes = {};
    this.listeners = {};
    this.parentNode = null;
    this._value = '';
    const props = {};
    this.style = { setProperty: (k, v) => { props[k] = String(v); }, getPropertyValue: k => props[k] ?? '' };
    const cls = new Set();
    this.classList = {
      add: (...c) => c.forEach(x => cls.add(x)),
      remove: (...c) => c.forEach(x => cls.delete(x)),
      toggle: (c, on = !cls.has(c)) => { if (on) cls.add(c); else cls.delete(c); return on; },
      contains: c => cls.has(c),
      _set: cls,
    };
    Object.assign(this, PROPS);
  }
  get className() { return [...this.classList._set].join(' '); }
  set className(v) { this.classList._set.clear(); String(v).split(/\s+/).filter(Boolean).forEach(c => this.classList._set.add(c)); }
  get type() { return this.attributes.type ?? (this.tagName === 'BUTTON' ? 'submit' : 'text'); }
  get value() { return this.tagName === 'OPTION' ? (this.attributes.value ?? this.textContent) : this._value; }
  set value(v) { this._value = String(v); }
  setAttribute(k, v) {
    if (k === 'class') this.className = v;
    else this.attributes[k] = String(v);
    if (k === 'value' && this.tagName !== 'OPTION') this._value = String(v);
    if (k === 'open') this.open = true;
  }
  getAttribute(k) { return k === 'class' ? this.className : this.attributes[k] ?? null; }
  removeAttribute(k) { delete this.attributes[k]; }
  append(...nodes) {
    for (const n of nodes) {
      const node = n instanceof FakeNode ? n : new FakeText(String(n));
      node.remove();
      node.parentNode = this;
      this.children.push(node);
    }
  }
  replaceChildren(...nodes) {
    for (const c of this.children) c.parentNode = null;
    this.children = [];
    this.append(...nodes);
  }
  remove() {
    if (!this.parentNode) return;
    this.parentNode.children = this.parentNode.children.filter(c => c !== this);
    this.parentNode = null;
  }
  get textContent() { return this.children.map(c => c.textContent).join(''); }
  set textContent(v) { this.replaceChildren(String(v)); }
  addEventListener(type, fn) { (this.listeners[type] ??= []).push(fn); }
  removeEventListener(type, fn) { this.listeners[type] = (this.listeners[type] ?? []).filter(f => f !== fn); }
  dispatch(type, init = {}) {
    let stopped = false;
    const event = { type, target: this, button: 0, clientX: 0, clientY: 0, deltaX: 0, deltaY: 0, shiftKey: false, ctrlKey: false, metaKey: false, altKey: false, key: '', code: '', pointerId: 1, ...init, preventDefault() {}, stopPropagation() { stopped = true; } };
    for (let node = this; node && !stopped; node = node.parentNode) for (const fn of node.listeners[type] ?? []) fn(event);
    return event;
  }
  click() { if (!this.disabled) this.dispatch('click'); }
  focus() { const prev = document.activeElement; document.activeElement = this; if (prev !== this) this.dispatch('focus'); }
  blur() { if (document.activeElement === this) { document.activeElement = document.body; this.dispatch('blur'); } }
  select() {}
  setPointerCapture() {}
  getContext() {
    // Every 2D call is a no-op that counts itself; measureText returns a width.
    const calls = (globalThis.canvasCalls ??= { n: 0 });
    return new Proxy({}, {
      get: (_, k) => (k === 'measureText' ? () => ({ width: 100 }) : () => { calls.n++; }),
      set: () => true,
    });
  }
  getBoundingClientRect() { return { left: 0, top: 0, width: 800, height: 300 }; }
  get clientWidth() { return 800; }
  get clientHeight() { return 300; }
  get offsetWidth() { return 800; }
  showModal() { this.setAttribute('open', ''); }
  close(v = this.returnValue) { this.returnValue = v; delete this.attributes.open; this.open = false; this.dispatch('close'); }
  matches(selector) { return selector.split(',').some(s => matchOne(this, s.trim())); }
  closest(selector) { for (let n = this; n; n = n.parentNode) if (n.matches?.(selector)) return n; return null; }
  *walk() { for (const c of this.children) if (!(c instanceof FakeText)) { yield c; yield* c.walk(); } }
  querySelectorAll(selector) { return [...this.walk()].filter(n => n.matches(selector)); }
  querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }
  scrollIntoView() { this.scrolledIntoView = true; }
}

class FakeText extends FakeNode {
  constructor(text) { super('#text'); this.text = text; }
  get textContent() { return this.text; }
  set textContent(v) { this.text = String(v); }
  matches() { return false; }
}

/** Matches compound selectors such as `button.tog.tog-mute[aria-pressed="true"]` or `#main`. */
function matchOne(node, selector) {
  const m = /^([a-z][a-z0-9]*)?((?:[.#][\w-]+)*)((?:\[[\w-]+(?:="[^"]*")?\])*)$/i.exec(selector);
  if (!m) throw new Error(`unsupported selector ${selector}`);
  const [, tag, simple, attrs] = m;
  if (tag && node.tagName !== tag.toUpperCase()) return false;
  for (const part of simple.match(/[.#][\w-]+/g) ?? []) {
    if (part[0] === '.' && !node.classList.contains(part.slice(1))) return false;
    if (part[0] === '#' && node.attributes.id !== part.slice(1)) return false;
  }
  for (const [, k, v] of attrs.matchAll(/\[([\w-]+)(?:="([^"]*)")?\]/g)) {
    const actual = node.getAttribute(k);
    if (actual == null || (v !== undefined && actual !== v)) return false;
  }
  return true;
}

export function installFakeDom() {
  const body = new FakeNode('body');
  const app = new FakeNode('div');
  app.setAttribute('id', 'app');
  for (const [tag, id] of [['header', 'top'], ['aside', 'side'], ['nav', 'tabs'], ['main', 'main'], ['footer', 'status']]) {
    const el = new FakeNode(tag);
    el.setAttribute('id', id);
    app.append(el);
  }
  body.append(app);
  const store = new Map();
  const document = {
    body,
    activeElement: body,
    hidden: false,
    createElement: tag => new FakeNode(tag),
    createElementNS: (_, tag) => new FakeNode(tag),
    getElementById: id => body.querySelector(`#${id}`),
    querySelector: s => body.querySelector(s),
    querySelectorAll: s => body.querySelectorAll(s),
    addEventListener: (type, fn) => body.addEventListener(type, fn),
  };
  Object.assign(globalThis, {
    document,
    window: globalThis,
    Node: FakeNode,
    Element: FakeNode,
    devicePixelRatio: 1,
    getSelection: () => ({ isCollapsed: true }),
    Path2D: class { moveTo() {} lineTo() {} closePath() {} },
    ResizeObserver: class { constructor(fn) { this.fn = fn; } observe() { queueMicrotask(this.fn); } },
    localStorage: { getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, String(v)) },
  });
  return document;
}
