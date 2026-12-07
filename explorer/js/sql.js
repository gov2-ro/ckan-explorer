import { el, clear, getJson, showError, debounce } from './dom.js';
import { safeHttps, plural } from './state.js';
import { simpleGrid } from './grid.js';
import { loadRecent } from './recent.js';

const $ = (id) => document.getElementById(id);
const ROW_LIMIT = 1000;
const EXAMPLE_RO = {            // the API names are English; the key is the example key of /openapi.json
  schools_by_county: 'Unități școlare pe județe, cu cele din mediul rural',
  top_buyers: 'Primii 10 cumpărători după valoarea estimată (RON), cu CUI',
  procedure_types: 'Proceduri după tip și stare',
  columns: 'Coloanele și tipurile unei vizualizări',
};
let seq = 0;

function setUrl(push) {
  const q = $('sql').value;
  history[push ? 'pushState' : 'replaceState'](null, '', q.trim() ? `/sql.html?q=${encodeURIComponent(q)}` : '/sql.html');
}

async function run(push = true) {
  const sql = $('sql').value.trim();
  const out = $('answer');
  if (!sql) { showError(out, 'Scrie o interogare.'); return; }
  setUrl(push);
  const mine = ++seq;
  clear(out, el('p', { text: 'Se rulează…' }));
  $('run').disabled = true;
  const t0 = performance.now();
  try {
    const r = await getJson('/v1/sql', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ sql }) });
    if (mine !== seq) return;
    const ms = Math.round(performance.now() - t0);
    const kids = [el('p', { class: 'g2-text-meta', text: `${plural(r.rows.length, 'rând', 'rânduri')} în ${ms} ms.` })];
    if (r.truncated) kids.push(el('div', { class: 'g2-inset', role: 'note' }, el('p', { text: `Răspunsul se oprește la ${ROW_LIMIT} de rânduri. Adaugă o condiție sau un LIMIT mai mic.` })));
    kids.push(simpleGrid(r.columns, r.rows, 'Răspunsul interogării'));
    const srcs = (r.source || []).filter((s) => safeHttps(s.dataset_url));
    if (srcs.length) {
      kids.push(el('p', { class: 'g2-text-meta' }, 'Surse: ', srcs.map((s, i) => [i ? ', ' : '', el('a', { href: s.dataset_url, rel: 'noopener noreferrer', text: s.dataset_url.replace('https://data.gov.ro/dataset/', '') }),
        ` (licență: ${s.licence || '—'})`])));
    }
    clear(out, kids);
  } catch (e) { if (mine === seq) showError(out, e); } finally { if (mine === seq) $('run').disabled = false; }
}

function insertAtCursor(text) {
  const t = $('sql'), a = t.selectionStart, b = t.selectionEnd;
  t.setRangeText(text, a, b, 'end');
  t.focus();
  setUrl(false);
}

async function examples() {
  try {
    const spec = await getJson('/openapi.json');
    const ex = spec.paths['/v1/sql'].post.requestBody.content['application/json'].examples || {};
    const sel = $('examples');
    for (const [k, v] of Object.entries(ex)) sel.append(el('option', { value: v.value.sql, text: Object.prototype.hasOwnProperty.call(EXAMPLE_RO, k) ? EXAMPLE_RO[k] : (v.summary || k) }));
    sel.addEventListener('change', () => { if (sel.value) { $('sql').value = sel.value; sel.value = ''; setUrl(false); } });
  } catch (e) { $('examples').disabled = true; }
}

function recent() {
  const list = loadRecent();
  clear($('recent'), list.length ? list.map((x) => el('li', null,
    el('a', { href: `/table.html?id=${x.id}`, text: x.title || x.id }), ' ',
    el('button', { class: 'view-btn g2-mono', type: 'button', title: 'Pune numele în interogare', text: x.view }))) : el('li', { class: 'g2-text-meta', text: 'Niciun tabel deschis încă.' }));
  for (const b of document.querySelectorAll('.view-btn')) b.addEventListener('click', () => insertAtCursor(b.textContent));
}

function init() {
  const q = new URLSearchParams(location.search).get('q');
  if (q) $('sql').value = q;
  $('run').addEventListener('click', () => run());
  $('sql').addEventListener('keydown', (ev) => { if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); run(); } });
  $('sql').addEventListener('input', debounce(() => setUrl(false), 300));
  addEventListener('popstate', () => { $('sql').value = new URLSearchParams(location.search).get('q') || ''; clear($('answer')); });
  examples();
  recent();
  if (q) run(false);
}
init();
