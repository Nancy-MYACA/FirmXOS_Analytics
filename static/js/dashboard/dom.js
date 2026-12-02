/**
 * dom.js — Tiny DOM helpers. Data is always inserted with textContent
 * (never innerHTML), so values typed into GHL can't inject markup.
 */

/**
 * el("button", {className: "x", text: "Hi", attrs: {type: "button"}, data: {key: "v"}, on: {click: fn}}, [children])
 */
export function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  const { className, text, attrs, data, on, title, hidden } = props;
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  if (title) node.title = title;
  if (hidden) node.hidden = true;
  if (attrs) Object.entries(attrs).forEach(([k, v]) => { if (v !== null && v !== undefined && v !== false) node.setAttribute(k, v === true ? "" : String(v)); });
  if (data) Object.entries(data).forEach(([k, v]) => { node.dataset[k] = String(v); });
  if (on) Object.entries(on).forEach(([evt, fn]) => node.addEventListener(evt, fn));
  (Array.isArray(children) ? children : [children]).forEach((child) => {
    if (child === null || child === undefined || child === false) return;
    node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
  });
  return node;
}

export function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
  return node;
}

export function debounce(fn, wait) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), wait);
  };
}
