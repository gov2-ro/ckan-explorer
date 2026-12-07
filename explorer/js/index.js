import { el, clear, getJson, showError, navLink, debounce } from './dom.js';
import {
  parseSearchQuery, buildSearchQuery, confidenceInfo, plural, fmtInt, tierInfo, kindText, tierParam, TIER_CHOICES, TIER_LABEL, seriesLine,
} from './state.js';

const PER_PAGE = 20;
const $ = (id) => document.getElementById(id);
const TABS = [['seturi', 'Seturi de date'], ['tabele', 'Tabele'], ['serii', 'Serii'], ['coloane', 'Coloane']];
const CHIPS = [
  ['CUI', { tab: 'tabele', col: 'cui' }], ['SIRUTA', { tab: 'coloane', q: 'siruta' }], ['județ', { tab: 'coloane', q: 'judet' }],
  ['an', { tab: 'tabele', col: 'an' }], ['buget', { tab: 'tabele', q: 'buget' }], ['achiziții', { tab: 'tabele', q: 'achizitii' }],
];
let state = parseSearchQuery(location.search);
let orgs = [];
let enriched = false;          // the API has enrich.duckdb: tiers, kinds and series
let seq = 0;

function url(st) { const q = buildSearchQuery(st); return q ? `/?${q}` : '/'; }

function go(next, push = true) {
  state = Object.assign({}, state, next);
  history[push ? 'pushState' : 'replaceState'](null, '', url(state));
  render();
}

function syncControls() {
  $('q').value = state.q;
  $('org').value = state.org;
  $('tier').value = state.tier;
}

function renderTabs() {
  clear($('tabs'), TABS.map(([k, label]) => navLink({ href: url(Object.assign({}, state, { tab: k, offset: 0 })), 'aria-current': state.tab === k ? 'page' : null }, label,
    () => go({ tab: k, offset: 0 }))));
  $('org').disabled = state.tab === 'coloane';
  $('tier').disabled = state.tab !== 'tabele';
  $('tier-field').hidden = !enriched;
}

function renderChips() {
  const kids = [el('span', { class: 'g2-text-meta', text: 'Repede: ' })];
  for (const [label, s] of CHIPS) {
    const next = Object.assign({ q: '', col: '', org: '', tier: 'AB', offset: 0 }, s);
    kids.push(navLink({ class: 'g2-chip', href: url(next) }, label, () => go(next)), ' ');
  }
  clear($('chips'), kids);
}

function tableCard(t) {
  const c = confidenceInfo(t.confidence);
  return el('li', { class: 'card' },
    el('h3', { class: 'g2-heading-item' }, el('a', { class: 'g2-link-title', href: `/table.html?id=${t.table_id}`, text: t.dataset || t.table_id })),
    el('p', { class: 'g2-text-meta' }, t.organization || '', ' · ', t.sheet_name || `foaia ${t.sheet_index + 1}`),
    el('p', { class: 'g2-text-meta' }, `${fmtInt(t.rows)} rânduri × ${fmtInt(t.columns)} coloane `, el('strong', { class: 'g2-tag', 'data-tone': c.tone, text: `${c.word} (${t.confidence.toFixed(2)})` })),
    el('p', { class: 'g2-text-meta' }, tierInfo(t.tier) ? el('strong', { class: 'g2-tag', 'data-tone': tierInfo(t.tier).tone, text: tierInfo(t.tier).word }) : null,
      ' ', kindText(t.kind) ? el('strong', { class: 'g2-tag', text: kindText(t.kind) }) : null,
      t.series_id != null ? [' ', el('a', { href: `/series.html?id=${t.series_id}`, text: 'parte dintr-o serie' })] : null),
    t.column_names && t.column_names.length ? el('p', { class: 'colnames g2-mono', text: t.column_names.join(', ') + (t.columns > t.column_names.length ? ', …' : '') }) : null);
}

function datasetCard(d) {
  return el('li', { class: 'card' },
    el('h3', { class: 'g2-heading-item' }, el('a', { class: 'g2-link-title', href: `/dataset.html?name=${encodeURIComponent(d.name)}`, text: d.title || d.name })),
    el('p', { class: 'g2-text-meta' }, d.org_title || '', ' · ', `${plural(d.tables, 'tabel', 'tabele')} în ${plural(d.resources, 'fișier', 'fișiere')}`));
}

function seriesCard(x) {
  return el('li', { class: 'card' },
    el('h3', { class: 'g2-heading-item' }, el('a', { class: 'g2-link-title', href: `/series.html?id=${x.series_id}`, text: x.title || `Seria ${x.series_id}` })),
    el('p', { class: 'g2-text-meta' }, x.organization || '', ' · ', seriesLine(x), ' · ', plural(x.columns, 'coloană', 'coloane')));
}

function columnGroups(items) {
  const groups = new Map();
  for (const c of items) {
    if (!groups.has(c.name)) groups.set(c.name, []);
    groups.get(c.name).push(c);
  }
  return [...groups].map(([name, list]) => el('li', { class: 'card' },
    el('h3', { class: 'g2-heading-item g2-mono', text: name }),
    el('p', { class: 'g2-text-meta', text: plural(list.length, 'tabel', 'tabele') }),
    el('ul', { class: 'plain' }, list.map((c) => el('li', null,
      el('a', { href: `/table.html?id=${c.table_id}`, text: c.dataset || c.table_id }),
      el('span', { class: 'g2-text-meta', text: ` · antet: „${c.source_text || c.name}” · ${c.type}` }))))));
}

async function search() {
  const mine = ++seq, out = $('out');
  const s = state, o = s.offset;
  let path;
  if (s.tab === 'coloane') path = `/v1/columns?limit=100&offset=${o}${s.q ? '&q=' + encodeURIComponent(s.q) : ''}`;
  else {
    const p = new URLSearchParams({ limit: String(PER_PAGE), offset: String(o) });
    if (s.q) p.set('q', s.q);
    if (s.org) p.set('org', s.org);
    if (s.tab === 'tabele' && s.col) p.set('column', s.col);
    if (s.tab === 'tabele' && enriched) p.set('tier', tierParam(s.tier));
    path = `/v1/${s.tab === 'tabele' ? 'tables' : s.tab === 'serii' ? 'series' : 'datasets'}?${p}`;
  }
  clear(out, el('p', { text: 'Se caută…' }));
  let r;
  try { r = await getJson(path); } catch (e) { if (mine === seq) showError(out, e); return; }
  if (mine !== seq) return;
  const per = s.tab === 'coloane' ? 100 : PER_PAGE;
  const head = [el('p', { class: 'g2-text-meta', text: `${fmtInt(r.total)} rezultate` })];
  if (s.col && s.tab === 'tabele') head.push(el('p', null, 'Coloana: ', el('span', { class: 'g2-mono', text: s.col }), ' ', navLink({ href: url(Object.assign({}, s, { col: '' })) }, 'șterge', () => go({ col: '', offset: 0 }))));
  if (s.tab === 'coloane') head.push(el('p', { class: 'g2-text-meta', text: 'Filtrele de organizație și de nivel nu se aplică la coloane. Coloanele sunt grupate după nume, pe pagina curentă.' }));
  if (!r.items.length) { clear(out, head, el('p', { text: 'Niciun rezultat.' })); return; }
  const cards = s.tab === 'tabele' ? r.items.map(tableCard) : s.tab === 'seturi' ? r.items.map(datasetCard) : s.tab === 'serii' ? r.items.map(seriesCard) : columnGroups(r.items);
  const pg = r.total > per ? pagerFor(r.total, o, per) : null;     // the columns tab has 100 items a page
  clear(out, head, el('ul', { class: 'results' }, cards), pg);
}

function pagerFor(total, offset, per) {
  const pages = Math.ceil(total / per), cur = Math.floor(offset / per) + 1;
  const link = (n, text, rel) => el('li', null, navLink({ href: url(Object.assign({}, state, { offset: (n - 1) * per })), rel,
    'aria-current': n === cur && !rel ? 'page' : null, 'aria-label': rel ? null : `Pagina ${n}` }, text || String(n), () => { go({ offset: (n - 1) * per }); scrollTo(0, 0); }));
  const items = [];
  if (cur > 1) items.push(link(cur - 1, 'Înapoi', 'prev'));
  for (let n = Math.max(1, cur - 2); n <= Math.min(pages, cur + 2); n++) items.push(link(n));
  if (cur < pages) items.push(link(cur + 1, 'Înainte', 'next'));
  return el('nav', { class: 'g2-pagination', 'aria-label': 'Paginare' },
    el('p', null, 'Pagina ', el('span', { class: 'g2-mono', text: cur }), ' din ', el('span', { class: 'g2-mono', text: pages })), el('ul', null, items));
}

async function home() {
  const out = $('out');
  clear(out, el('p', { text: 'Se încarcă…' }));
  try {
    const [h, o] = await Promise.all([getJson('/v1/health'), getJson('/v1/organizations')]);
    clear(out,
      el('p', { class: 'g2-heading-section', text: `${fmtInt(h.tables)} tabele din ${fmtInt(h.datasets)} seturi de date` }),
      el('p', { class: 'g2-text-meta', text: `${h.resources_ok} fișiere citite din ${h.resources}. Ultima citire: ${String(h.parsed_at).slice(0, 10)}.` }),
      el('h2', { class: 'g2-heading-item', text: 'Organizațiile cu cele mai multe tabele' }),
      el('ul', { class: 'plain orgs' }, o.items.slice(0, 12).map((x) => el('li', null,
        navLink({ href: url({ tab: 'seturi', org: x.slug, q: '', col: '', tier: 'AB', offset: 0 }) }, x.title || x.slug, () => go({ org: x.slug, offset: 0 })),
        el('span', { class: 'g2-text-meta', text: ` · ${plural(x.tables, 'tabel', 'tabele')} în ${plural(x.datasets, 'set', 'seturi')} de date` })))));
  } catch (e) { showError(out, e); }
}

function render() {
  syncControls();
  renderTabs();
  renderChips();
  if (!state.q && !state.org && !state.col && state.offset === 0 && state.tab === 'seturi') home(); else search();
}

async function init() {
  $('search-form').addEventListener('submit', (ev) => { ev.preventDefault(); go({ q: $('q').value.trim(), offset: 0 }); });
  $('q').addEventListener('input', debounce(() => { const q = $('q').value.trim(); if (q !== state.q) go({ q, offset: 0 }, false); }, 300));
  $('org').addEventListener('change', () => go({ org: $('org').value, offset: 0 }));
  $('tier').addEventListener('change', () => go({ tier: $('tier').value, offset: 0 }));
  addEventListener('popstate', () => { state = parseSearchQuery(location.search); render(); });
  $('tier').append(...TIER_CHOICES.map((c) => el('option', { value: c, text: TIER_LABEL[c] })));
  try { enriched = Boolean((await getJson('/v1/health')).enriched); } catch (e) { /* no tier filter */ }
  try {
    orgs = (await getJson('/v1/organizations')).items;
    $('org').append(...orgs.map((o) => el('option', { value: o.slug, text: `${o.title || o.slug} (${o.tables})` })));
  } catch (e) { /* the filter stays with "toate" */ }
  render();
}
init();
