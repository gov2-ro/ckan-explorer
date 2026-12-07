// Small DOM helpers. All text goes in as text nodes: never as HTML.

export function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'text') e.textContent = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? '' : String(v));
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    e.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return e;
}

export function clear(node, ...kids) {
  node.replaceChildren(...kids.flat(Infinity).filter(Boolean));
}

export function debounce(fn, ms) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

export async function getJson(url, opts) {
  let r;
  try { r = await fetch(url, opts); } catch (e) { throw new Error('Nu pot ajunge la serverul API.'); }
  let body = null;
  try { body = await r.json(); } catch (e) { /* not JSON */ }
  if (!r.ok) throw new Error((body && body.error) || (body && typeof body.detail === 'string' && body.detail) || `Eroare ${r.status}`);
  return body;
}

export function showError(node, err) {
  clear(node, el('div', { class: 'g2-inset', role: 'alert' }, el('p', { text: `Eroare: ${err.message || err}` })));
}

export function copyText(text) {
  if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(text).then(() => true, () => false);
  return Promise.resolve(false);
}

// Link that changes the URL with pushState and calls `go()`; a plain click only.
export function navLink(attrs, text, go) {
  return el('a', Object.assign({}, attrs, {
    onclick: (ev) => { if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.button) return; ev.preventDefault(); go(); },
  }), text);
}
