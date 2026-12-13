// A minimal DOM for rendering viewer modules under Node: elements, attributes, events,
// children, focus and `querySelector` by tag name.

class FakeNode {}

class FakeText extends FakeNode {
  constructor(text) {
    super();
    this.textContent = text;
  }
}

class FakeElement extends FakeNode {
  constructor(tag) {
    super();
    this.tagName = tag.toUpperCase();
    this.attributes = {};
    this.listeners = {};
    this.childNodes = [];
    this.className = "";
  }

  get children() {
    return this.childNodes.filter((child) => child instanceof FakeElement);
  }

  get textContent() {
    return this.childNodes.map((child) => child.textContent).join("");
  }

  set textContent(text) {
    this.childNodes = [new FakeText(String(text))];
  }

  setAttribute(key, value) { this.attributes[key] = String(value); }
  getAttribute(key) { return this.attributes[key] ?? null; }
  addEventListener(type, listener) { (this.listeners[type] ||= []).push(listener); }
  append(...nodes) { this.childNodes.push(...nodes); }
  replaceChildren(...nodes) { this.childNodes = nodes; }
  focus() { globalThis.document.activeElement = this; }

  click() {
    const event = { stopped: false, stopPropagation() { this.stopped = true; } };
    for (const node of [this, ...this.ancestors()]) {
      for (const listener of node.listeners.click || []) listener(event);
      if (event.stopped) break;
    }
  }

  ancestors() {
    const list = [];
    for (let node = this.parent; node; node = node.parent) list.push(node);
    return list;
  }

  querySelectorAll(tag) {
    const found = [];
    for (const child of this.children) {
      child.parent = this;
      if (child.tagName === tag.toUpperCase()) found.push(child);
      found.push(...child.querySelectorAll(tag));
    }
    return found;
  }

  querySelector(tag) {
    return this.querySelectorAll(tag)[0] ?? null;
  }
}

export function installFakeDom() {
  globalThis.Node = FakeNode;
  globalThis.document = {
    activeElement: null,
    createElement: (tag) => new FakeElement(tag),
    createElementNS: (_namespace, tag) => new FakeElement(tag),
    createTextNode: (text) => new FakeText(text),
  };
  return () => new FakeElement("section");
}
