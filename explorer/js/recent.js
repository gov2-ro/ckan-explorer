// The tables that the user opened: a convenience in local storage. The page works without it.
const KEY = 'explorer.recent';

export function loadRecent() {
  try { const v = JSON.parse(localStorage.getItem(KEY) || '[]'); return Array.isArray(v) ? v : []; } catch (e) { return []; }
}

export function addRecent(item) {
  try {
    const list = loadRecent().filter((x) => x.id !== item.id);
    list.unshift({ id: String(item.id), view: String(item.view), title: String(item.title || '') });
    localStorage.setItem(KEY, JSON.stringify(list.slice(0, 20)));
  } catch (e) { /* storage blocked: ignore */ }
}
