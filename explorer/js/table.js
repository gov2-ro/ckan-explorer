import { el, clear, getJson, showError, navLink, debounce, copyText } from './dom.js';
import {
  PAGE_SIZE, MAX_COLS, columnsParam, fmtInt, plural, parseTableQuery, buildTableQuery, rowsUrl, columnKind, fmtCell, safeHttps,
  confidenceInfo, issueText, citation, tierInfo, kindText, seriesLine, periodSourceText, memberIssueText,
} from './state.js';
import { addRecent } from './recent.js';
import { cellNode } from './grid.js';

const $ = (id) => document.getElementById(id);
const SERIES = location.pathname === '/series.html';      // the same page code shows a series: st.id is the series number
const TAB_LABEL = [['date', 'Date'], ...(SERIES ? [['fisiere', 'Fișiere']] : []), ['coloane', 'Coloane'], ['api', 'API'], ['sql', 'SQL']];
const KIND = SERIES ? 'series' : 'tables';
const base = () => `/v1/${KIND}/${st.id}`;
const MAX_SELECT = 30;                     // a value list of this size or smaller becomes a <select>
let st = parseTableQuery(location.search);
let meta = null, resource = null, cols = [], shown = [], hasTotal = false;       // shown: the columns of the grid (at most MAX_COLS)
let seq = 0;
const valuesCache = new Map();             // column name -> promise of the values answer
let grid = null;                           // handles of the data grid (see buildGrid)

const url = (s) => `/${SERIES ? 'series' : 'table'}.html?${buildTableQuery(s)}`;

function go(next, push = true) {
  const tabChanged = next.tab !== undefined && next.tab !== st.tab;
  st = Object.assign({}, st, next);
  history[push ? 'pushState' : 'replaceState'](null, '', url(st));
  if (tabChanged) renderTabs();
  if (tabChanged || !grid) renderPanel(); else refreshData();
}

// ---------------------------------------------------------------- header
function crumbs() {
  if (SERIES) {
    const items = [el('li', null, el('a', { class: 'g2-link-quiet', href: '/', text: 'Acasă' }))];
    if (meta.organization_name) items.push(el('li', null, el('a', { class: 'g2-link-quiet', href: `/?org=${encodeURIComponent(meta.organization_name)}`, text: meta.organization || meta.organization_name })));
    items.push(el('li', { 'aria-current': 'page', text: 'Serie' }));
    clear($('crumbs'), items);
    return;
  }
  const items = [el('li', null, el('a', { class: 'g2-link-quiet', href: '/', text: 'Acasă' }))];
  if (meta.organization_name) items.push(el('li', null, el('a', { class: 'g2-link-quiet', href: `/?org=${encodeURIComponent(meta.organization_name)}`, text: meta.organization || meta.organization_name })));
  if (meta.dataset_name) items.push(el('li', null, el('a', { class: 'g2-link-quiet', href: `/dataset.html?name=${encodeURIComponent(meta.dataset_name)}`, text: meta.dataset || meta.dataset_name })));
  if (resource) items.push(el('li', null, el('a', { class: 'g2-link-quiet', href: `/dataset.html?name=${encodeURIComponent(meta.dataset_name)}#${meta.resource_id}`, text: resource.name || meta.resource_id })));
  items.push(el('li', { 'aria-current': 'page', text: meta.sheet_name || `foaia ${meta.sheet_index + 1}` }));
  clear($('crumbs'), items);
}

function seriesSourceBlock() {
  const s = meta.source || {};
  const links = (s.dataset_urls || []).map((u) => safeHttps(u)).filter(Boolean);
  return el('section', { 'aria-labelledby': 'src-h' },
    el('h2', { class: 'g2-heading-item', id: 'src-h', text: 'Sursa' }),
    el('dl', { class: 'g2-summary-list' },
      el('div', null, el('dt', { text: 'Seturi de date' }), el('dd', { text: fmtInt(s.datasets || 0) })),
      el('div', null, el('dt', { text: 'Licență' }), el('dd', { text: (s.licences || []).join(', ') || '—' }))),
    links.length ? el('details', { class: 'notes-box' }, el('summary', { text: links.length < (s.datasets || 0) ? `Seturile de date pe data.gov.ro (primele ${links.length})` : links.length === 1 ? 'Setul de date pe data.gov.ro' : 'Seturile de date pe data.gov.ro' }),
      el('ul', { class: 'plain' }, links.map((u) => el('li', null, el('a', { href: u, rel: 'noopener noreferrer', text: u }))))) : null);
}

function sourceBlock() {
  const s = meta.source || {};
  const ds = safeHttps(s.dataset_url), file = safeHttps(s.resource_url);
  const note = el('div', { class: 'g2-inset cite', hidden: true });
  const btn = el('button', { class: 'g2-btn g2-secondary', type: 'button' }, 'Citează');
  btn.addEventListener('click', async () => {
    const text = citation(s, `${meta.dataset || meta.table_id}, ${meta.sheet_name || ''}`.replace(/, $/, ''), new Date().toISOString().slice(0, 10));
    const ok = await copyText(text);
    clear(note, el('p', { text }), el('p', { class: 'g2-text-meta', text: ok ? 'Citarea este copiată.' : 'Copiază citarea de mai sus.' }));
    note.hidden = false;
  });
  return el('section', { 'aria-labelledby': 'src-h' },
    el('h2', { class: 'g2-heading-item', id: 'src-h', text: 'Sursa' }),
    el('dl', { class: 'g2-summary-list' },
      el('div', null, el('dt', { text: 'Set de date' }), el('dd', null, ds ? el('a', { href: ds, rel: 'noopener noreferrer', text: meta.dataset || ds }) : (meta.dataset || '—'))),
      el('div', null, el('dt', { text: 'Fișier' }), el('dd', null, file ? el('a', { href: file, rel: 'noopener noreferrer', text: (resource && resource.name) || file }) : '—')),
      el('div', null, el('dt', { text: 'Licență' }), el('dd', { text: s.licence || '—' })),
      el('div', null, el('dt', { text: 'Citit la' }), el('dd', { text: `${String(s.parsed_at || '—').slice(0, 10)} (parser v${s.parser_version})` }))),
    btn, note);
}

function renderSeriesHead() {
  const d = meta.drift_examples || [];
  const kids = [
    el('h1', { class: 'g2-heading-page', text: meta.title || `Seria ${st.id}` }),
    el('p', null, `${seriesLine(meta)}. ${fmtInt(meta.rows)} rânduri × ${fmtInt(meta.columns)} coloane. `,
      el('strong', { class: 'g2-tag', 'data-tone': 'success', text: 'serie' })),
    el('p', { class: 'g2-text-meta', text: 'O serie este același tabel, publicat din nou pentru fiecare perioadă. Coloana „period” spune perioada fiecărui rând.' }),
  ];
  if (meta.duplicate_period_members) kids.push(el('div', { class: 'g2-notice', role: 'region', 'aria-labelledby': 'warn-h' },
    el('h2', { id: 'warn-h', text: 'Perioade care se repetă' }),
    el('p', { text: `${fmtInt(meta.duplicate_period_members)} fișiere au aceeași perioadă ca alt fișier. Verifică lista de fișiere.` })));
  if (meta.repeated_content_members) kids.push(el('div', { class: 'g2-notice', role: 'region', 'aria-labelledby': 'rep-h' },
    el('h2', { id: 'rep-h', text: 'Conținut repetat' }),
    el('p', { text: `${plural(meta.repeated_content_members, 'fișier are', 'fișiere au')} exact aceleași rânduri ca un fișier dintr-o perioadă mai veche. Verifică dacă sursa a publicat din nou aceleași date.` })));
  if (meta.duplicate_content_members) kids.push(el('p', { class: 'g2-text-meta', text: `${plural(meta.duplicate_content_members, 'fișier este duplicat', 'fișiere sunt duplicate')} (aceeași perioadă, aceleași rânduri). Seria le omite.` }));
  if (meta.weak_period_members) kids.push(el('p', { class: 'g2-text-meta', text: `${fmtInt(meta.weak_period_members)} fișiere au perioada luată din data încărcării (nesigur).` }));
  if (meta.columns_added || meta.columns_removed || meta.columns_renamed) {
    kids.push(el('details', { class: 'notes-box' }, el('summary', { text: `Antetul s-a schimbat: ${meta.columns_added} coloane adăugate, ${meta.columns_removed} scoase, ${meta.columns_renamed} redenumite` }),
      el('ul', { class: 'plain' }, d.map((x) => el('li', { text: x })))));
  }
  kids.push(seriesSourceBlock());
  clear($('head'), kids);
}

function renderHead() {
  if (SERIES) return renderSeriesHead();
  const c = confidenceInfo(meta.confidence);
  const issues = (meta.issues || []);
  const kids = [
    el('h1', { class: 'g2-heading-page', text: `${meta.dataset || meta.table_id}${meta.sheet_name ? ' · ' + meta.sheet_name : ''}` }),
    el('p', null, `${fmtInt(meta.rows)} rânduri × ${fmtInt(meta.columns)} coloane `, el('strong', { class: 'g2-tag', 'data-tone': c.tone, text: `${c.word} (${meta.confidence.toFixed(2)})` }),
      ' ', tierInfo(meta.tier) ? el('strong', { class: 'g2-tag', 'data-tone': tierInfo(meta.tier).tone, text: tierInfo(meta.tier).word }) : null,
      ' ', kindText(meta.kind) ? el('strong', { class: 'g2-tag', text: kindText(meta.kind) }) : null),
  ];
  if (meta.series) kids.push(el('p', null, el('a', { href: `/series.html?id=${meta.series.series_id}`, text: seriesLine(meta.series) }), ' (același tabel în alte perioade)'));
  if (meta.translation_of) kids.push(el('p', null, 'Traducere în engleză a ', el('a', { href: `/table.html?id=${meta.translation_of}`, text: 'tabelului în română' }), '.'));
  if (meta.confidence < 0.7) {
    kids.push(el('div', { class: 'g2-notice', role: 'region', 'aria-labelledby': 'warn-h' },
      el('h2', { id: 'warn-h', text: 'Verifică tabelul în fișierul sursă' }),
      el('p', { text: 'Parserul nu este sigur de antetul sau de marginile acestui tabel. Compară datele cu fișierul original.' })));
  }
  if (issues.length) kids.push(el('ul', { class: 'issues' }, issues.map((i) => el('li', { text: issueText(i) }))));
  if (meta.notes) kids.push(el('details', { class: 'notes-box' }, el('summary', { text: 'Note din fișier' }), el('div', { class: 'notes', text: meta.notes })));
  kids.push(sourceBlock());
  clear($('head'), kids);
}

function renderTabs() {
  clear($('tabs'), TAB_LABEL.map(([k, label]) => navLink({ href: url(Object.assign({}, st, { tab: k })), 'aria-current': st.tab === k ? 'page' : null }, label, () => go({ tab: k }))));
}

// ---------------------------------------------------------------- panels
function renderPanel() {
  grid = null;
  seq++;
  const p = $('panel');
  if (st.tab === 'fisiere' && SERIES) return clear(p, membersPanel());
  if (st.tab === 'coloane') return clear(p, columnsPanel());
  if (st.tab === 'api') return clear(p, apiPanel());
  if (st.tab === 'sql') return clear(p, sqlPanel());
  buildGrid(p);
  refreshData();
}

function membersPanel() {
  const rows = meta.members_list || [];
  return el('div', { class: 'g2-table-wrap', role: 'region', 'aria-label': 'Fișierele seriei', tabindex: '0' },
    el('table', { class: 'g2-table' }, el('caption', { class: 'sr-only', text: 'Fișierele seriei, cu perioada fiecăruia' }),
      el('thead', null, el('tr', null, ['Perioada', 'De unde vine perioada', 'Set de date', 'Fișier', 'Foaie', 'Rânduri', 'Probleme'].map((h) => el('th', { scope: 'col', text: h })))),
      el('tbody', null, rows.map((m) => el('tr', null,
        el('td', { class: 'g2-mono', text: m.period || '—' }), el('td', { text: periodSourceText(m.period_source) }),
        el('td', { text: m.dataset || '' }),
        el('td', null, el('a', { href: `/table.html?id=${m.table_id}`, text: m.resource_name || m.table_id })),
        el('td', { text: m.sheet_name || '' }), el('td', { class: 'g2-cell-num', text: fmtInt(m.rows) }),
        el('td', { text: memberIssueText(m) }))))));
}

function columnsPanel() {
  return el('div', { class: 'g2-table-wrap', role: 'region', 'aria-label': 'Coloanele tabelului', tabindex: '0' },
    el('table', { class: 'g2-table' }, el('caption', { class: 'sr-only', text: 'Coloanele tabelului' }),
      el('thead', null, el('tr', null, ['Poziție', 'Antet din fișier', 'Nume SQL', 'Tip', 'Celule goale'].map((h) => el('th', { scope: 'col', text: h })))),
      el('tbody', null, cols.map((c) => el('tr', null,
        el('td', { class: 'g2-cell-num', text: c.position }), el('td', { text: c.source_text || '' }), el('td', { class: 'g2-mono', text: c.name }),
        el('td', { text: c.type }), el('td', { class: 'g2-cell-num', text: c.empty_share == null ? '' : `${(c.empty_share * 100).toFixed(1)}%` }))))));
}

function absolute(path) { return location.origin + path; }

function apiPanel() {
  const rows = rowsUrl(st, [['_limit', '100']], KIND);
  const row = (label, path) => el('div', null, el('dt', { text: label }), el('dd', null, el('a', { class: 'g2-mono', href: path, text: absolute(path) })));
  const first = cols[0] ? cols[0].name : '';
  return el('div', null,
    el('dl', { class: 'g2-summary-list' },
      row(SERIES ? 'Descrierea seriei' : 'Descrierea tabelului', base()),
      row('Rânduri (cu filtrele curente)', rows),
      row('Rânduri în format CSV', rowsUrl(st, [['_format', 'csv'], ['_limit', '1000']], KIND)),
      first ? row('Valorile unei coloane', `${base()}/columns/${encodeURIComponent(first)}/values?limit=20`) : null,
      el('div', null, el('dt', { text: 'Nume de vizualizare SQL' }), el('dd', { class: 'g2-mono', text: meta.view }))),
    el('p', null, 'Documentația completă: ', el('a', { href: '/docs', text: '/docs' }), '. Punctul pentru asistenți AI (MCP): ', el('span', { class: 'g2-mono', text: absolute('/mcp') }), '.'));
}

function sqlPanel() {
  const q = `select * from ${meta.view} limit 100`;
  return el('div', null,
    el('p', null, SERIES ? 'Numele de vizualizare al seriei este ' : 'Numele de vizualizare al tabelului este ', el('span', { class: 'g2-mono', text: meta.view }), '.'),
    el('p', null, el('a', { class: 'g2-btn', href: `/sql.html?q=${encodeURIComponent(q)}`, text: 'Deschide în pagina SQL' })));
}

// ---------------------------------------------------------------- data grid
// The system column `_total` (true on a totals row) is not a grid column: it marks a row.
function setColumns(list) {
  cols = list.filter((c) => !c.system);
  hasTotal = list.some((c) => c.name === '_total');
  shown = cols.slice(0, MAX_COLS);
}

function labelOf(c) { return c.source_text || c.name; }

function buildGrid(p) {
  const status = el('p', { class: 'g2-text-meta', role: 'status' });
  const actions = el('p', { class: 'actions' });
  const errBox = el('div');
  const tbody = el('tbody');
  const pagerBox = el('div');
  const ths = new Map();
  const ctls = shown.map((c) => makeFilter(c));
  const head1 = el('tr', null, shown.map((c) => {
    const b = el('button', { class: 'sort-btn', type: 'button', title: `Nume SQL: ${c.name}`, text: labelOf(c) });
    b.addEventListener('click', () => {
      const cur = st.sort === c.name ? 'asc' : st.sort === `-${c.name}` ? 'desc' : 'none';
      go({ sort: cur === 'none' ? c.name : cur === 'asc' ? `-${c.name}` : '', offset: 0 });
    });
    const th = el('th', { scope: 'col', class: columnKind(c.type) === 'number' ? 'g2-cell-num' : null, 'aria-sort': 'none' }, b);
    ths.set(c.name, th);
    return th;
  }));
  const head2 = el('tr', { class: 'filter-row' }, shown.map((c, i) => el('td', null, ctls[i].node)));
  const wrap = el('div', { class: 'g2-table-wrap grid-wrap', role: 'region', 'aria-label': 'Datele tabelului', tabindex: '0' },
    el('table', { class: 'g2-table' }, el('caption', { class: 'sr-only', text: 'Datele tabelului' }), el('thead', null, head1, head2), tbody));
  const wide = cols.length > MAX_COLS
    ? el('div', { class: 'g2-inset', role: 'note' }, el('p', { text: `Tabelul are ${fmtInt(cols.length)} de coloane. Grila arată primele ${MAX_COLS}. Pentru restul, folosește SQL sau CSV.` }))
    : null;
  clear(p, wide, actions, status, errBox, wrap, pagerBox);
  grid = { status, actions, errBox, tbody, pagerBox, ths, ctls };
  for (const ctl of ctls) ctl.bind(commitFilters);
  syncFilters();
}

function syncFilters() {          // the controls take their values from the URL state
  for (const ctl of grid.ctls) {
    ctl.set(st.filters.filter((x) => x.col === ctl.col.name));
  }
}

function collectFilters() {
  const out = [];
  for (const ctl of grid.ctls) out.push(...ctl.get());
  return out;
}

const typed = debounce(() => go({ filters: collectFilters(), offset: 0 }, false), 300);
function commitFilters(push) { if (push) go({ filters: collectFilters(), offset: 0 }); else typed(); }

function opLabel(op) { return { eq: '=', gt: '>', lt: '<', contains: 'conține' }[op]; }

// One filter control per column. get() gives {col, op, value} or null.
function makeFilter(c) {
  const kind = columnKind(c.type), name = c.name, aria = `Filtru: ${labelOf(c)}`;
  const node = el('div', { class: kind === 'date' ? 'filter filter-date' : 'filter' });
  let op = kind === 'number' ? 'eq' : 'contains';
  let input = null, select = null, opSel = null, commit = () => {};

  const mkInput = (val) => {
    input = el('input', { class: 'g2-input', type: 'text', 'aria-label': aria, placeholder: kind === 'number' ? 'valoare' : 'conține…', autocomplete: 'off', inputmode: kind === 'number' ? 'decimal' : null });
    input.value = val;
    input.addEventListener('input', () => { if (kind !== 'number') op = 'contains'; commit(false); });
    input.addEventListener('keydown', (ev) => { if (ev.key === 'Enter') commit(true); });
    input.addEventListener('blur', () => { if (input && input.value.trim() !== (lastCommitted())) commit(true); });
    if (kind === 'text') input.addEventListener('focus', loadValues, { once: true });
    return input;
  };
  const lastCommitted = () => { const f = st.filters.find((x) => x.col === name); return f ? f.value : ''; };
  const mkSelect = (options, val) => {
    select = el('select', { class: 'g2-input', 'aria-label': aria }, el('option', { value: '', text: '(toate)' }),
      options.map((o) => el('option', { value: String(o.value), text: o.count != null ? `${fmtCell(o.value)} (${fmtInt(o.count)})` : fmtCell(o.value) })));
    select.value = val;
    select.addEventListener('change', () => { op = 'eq'; commit(true); });
    return select;
  };
  const draw = (...kids) => { clear(node, kids); };

  async function loadValues() {
    if (!valuesCache.has(name)) valuesCache.set(name, getJson(`${base()}/columns/${encodeURIComponent(name)}/values?limit=${MAX_SELECT}`).catch(() => null));
    const r = await valuesCache.get(name);
    if (!r || r.distinct > MAX_SELECT || !input || input.value !== '' || select) return;
    const hadFocus = document.activeElement === input;
    input = null;
    draw(mkSelect(r.values, ''));
    if (hadFocus) select.focus();
  }

  if (kind === 'number') {
    opSel = el('select', { class: 'g2-input op', 'aria-label': `${aria} (operator)` }, ['eq', 'gt', 'lt'].map((o) => el('option', { value: o, text: opLabel(o) })));
    opSel.addEventListener('change', () => { op = opSel.value; if (input && input.value.trim()) commit(true); });
  }

  if (kind === 'date') return dateFilter(c, node, aria);

  return {
    col: c, node,
    bind(fn) { commit = fn; },
    set(list) {
      const newOp = list[0] ? list[0].op : null, value = list[0] ? list[0].value : '';
      select = null; input = null;
      if (kind === 'boolean') { draw(mkSelect([{ value: 'true' }, { value: 'false' }], value)); op = 'eq'; return; }
      op = newOp || (kind === 'number' ? 'eq' : 'contains');
      if (kind === 'number') { opSel.value = op; draw(opSel, mkInput(value)); } else draw(mkInput(value));
    },
    get() {
      const v = (select ? select.value : input ? input.value : '').trim();
      return v === '' ? [] : [{ col: name, op: select ? 'eq' : op, value: v }];
    },
  };
}

// A date column: two date fields. "după" gives __gt and "înainte de" gives __lt; both bounds are exclusive.
function dateFilter(c, node, aria) {
  const mk = (word) => {
    const input = el('input', { class: 'g2-input', type: 'date', 'aria-label': `${aria} (${word})` });
    return { input, label: el('label', { class: 'date-pair' }, el('span', { text: word }), input) };
  };
  const gt = mk('după', 'gt'), lt = mk('înainte de', 'lt');
  clear(node, gt.label, lt.label);
  return {
    col: c, node,
    bind(fn) { for (const x of [gt, lt]) x.input.addEventListener('change', () => fn(true)); },
    set(list) {
      gt.input.value = (list.find((f) => f.op === 'gt') || {}).value || '';
      lt.input.value = (list.find((f) => f.op === 'lt') || {}).value || '';
    },
    get() {
      const out = [];
      if (gt.input.value) out.push({ col: c.name, op: 'gt', value: gt.input.value });
      if (lt.input.value) out.push({ col: c.name, op: 'lt', value: lt.input.value });
      return out;
    },
  };
}

async function refreshData() {
  const mine = ++seq, g = grid;
  for (const [name, th] of g.ths) th.setAttribute('aria-sort', st.sort === name ? 'ascending' : st.sort === `-${name}` ? 'descending' : 'none');
  const csv = rowsUrl(st, [['_format', 'csv'], ['_limit', '1000']], KIND);
  const api = rowsUrl(st, [['_limit', String(PAGE_SIZE)], ['_offset', String(st.offset)], ...columnsParam(cols)], KIND);     // the CSV link keeps all columns
  const copyBtn = el('button', { class: 'g2-btn g2-secondary', type: 'button', text: 'Copiază URL-ul API' });
  const msg = el('span', { class: 'g2-text-meta', role: 'status' });
  copyBtn.addEventListener('click', async () => { msg.textContent = (await copyText(absolute(api))) ? 'URL-ul este copiat.' : 'Nu pot copia. Folosește fila API.'; });
  const hide = el('input', { type: 'checkbox', id: 'hide-totals' });
  hide.checked = st.totals === 'exclude';
  hide.addEventListener('change', () => go({ totals: hide.checked ? 'exclude' : '', offset: 0 }));
  clear(g.actions,
    hasTotal ? [el('label', { class: 'check' }, hide, ' Ascunde rândurile de total'), ' '] : null,
    el('a', { class: 'g2-btn g2-secondary', href: csv, download: '', text: 'Descarcă CSV' }), ' ', copyBtn, ' ', msg,
    st.filters.length ? [' ', navLink({ href: url(Object.assign({}, st, { filters: [], offset: 0 })) }, 'Șterge filtrele', () => { go({ filters: [], offset: 0 }); syncFilters(); })] : null,
    el('span', { class: 'g2-text-meta hint-csv', text: ' CSV: cel mult 1000 de rânduri.' }));
  g.status.textContent = 'Se încarcă…';
  clear(g.errBox);
  let r;
  try { r = await getJson(api); } catch (e) {
    if (mine !== seq) return;
    g.status.textContent = '';
    showError(g.errBox, e);
    clear(g.tbody); clear(g.pagerBox);
    return;
  }
  if (mine !== seq) return;
  const numeric = shown.map((c) => columnKind(c.type) === 'number');
  const ti = r.columns.indexOf('_total');         // the last value of a row; shown as a mark, not as a cell
  clear(g.tbody, r.rows.map((row) => {
    const isTotal = ti >= 0 && row[ti] === true;
    const cells = (ti >= 0 ? row.filter((_, i) => i !== ti) : row).map((v, i) => cellNode(v, numeric[i]));
    if (isTotal && cells.length) cells[0].prepend(el('strong', { class: 'g2-tag total-tag', text: 'total' }), ' ');
    return el('tr', { class: isTotal ? 'total-row' : null }, cells);
  }));
  const filtered = st.filters.length ? ` din ${fmtInt(meta.rows)} în ${SERIES ? 'serie' : 'tabel'}` : '';
  g.status.textContent = r.total ? `${fmtInt(r.total)} ${r.total === 1 ? 'rând' : 'rânduri'} se potrivesc${filtered}. Se arată ${fmtInt(r.offset + 1)}–${fmtInt(r.offset + r.rows.length)}.` : `Niciun rând nu se potrivește${filtered}.`;
  clear(g.pagerBox, pager(r.total));
}

function pager(total) {
  if (total <= PAGE_SIZE) return null;
  const pages = Math.ceil(total / PAGE_SIZE), cur = Math.floor(st.offset / PAGE_SIZE) + 1;
  const link = (n, text, rel) => el('li', null, navLink({ href: url(Object.assign({}, st, { offset: (n - 1) * PAGE_SIZE })), rel,
    'aria-current': n === cur && !rel ? 'page' : null, 'aria-label': rel ? null : `Pagina ${n}` }, text || String(n), () => go({ offset: (n - 1) * PAGE_SIZE })));
  const items = [];
  if (cur > 1) items.push(link(cur - 1, 'Înapoi', 'prev'));
  for (let n = Math.max(1, cur - 2); n <= Math.min(pages, cur + 2); n++) items.push(link(n));
  if (cur < pages) items.push(link(cur + 1, 'Înainte', 'next'));
  return el('nav', { class: 'g2-pagination', 'aria-label': 'Paginare' },
    el('p', null, 'Pagina ', el('span', { class: 'g2-mono', text: cur }), ' din ', el('span', { class: 'g2-mono', text: pages })), el('ul', null, items));
}

// ---------------------------------------------------------------- start
async function loadSeries() {
  if (!/^[0-9a-f]{10}$/.test(st.id)) { showError($('head'), 'Adresa seriei nu este validă.'); return; }
  try {
    meta = await getJson(`/v1/series/${st.id}`);
    meta.rows = (meta.members_list || []).filter((m) => !m.duplicate_of).reduce((n, m) => n + (m.rows || 0), 0);
    meta.columns = meta.column_list.filter((c) => !c.system).length;
    setColumns(meta.column_list);
  } catch (e) { showError($('head'), e); return; }
  document.title = `${meta.title || 'Serie'} · Explorator data.gov.ro`;
  crumbs(); renderHead(); renderTabs(); renderPanel();
}

async function load() {
  if (SERIES) return loadSeries();
  if (!/^[0-9a-f-]{36}\/\d+\/\d+$/.test(st.id)) { showError($('head'), 'Adresa tabelului nu este validă.'); return; }
  try {
    const [m, r] = await Promise.all([getJson(`/v1/tables/${st.id}`), getJson(`/v1/resources/${st.id.split('/')[0]}`).catch(() => null)]);
    meta = m; resource = r; setColumns(m.column_list);
  } catch (e) { showError($('head'), e); return; }
  document.title = `${meta.dataset || 'Tabel'} · Explorator data.gov.ro`;
  addRecent({ id: st.id, view: meta.view, title: meta.dataset });
  crumbs(); renderHead(); renderTabs(); renderPanel();
}

addEventListener('popstate', () => {
  const was = st;
  st = parseTableQuery(location.search);
  if (!meta || st.id !== was.id) { location.reload(); return; }
  renderTabs();
  if (st.tab !== was.tab || !grid) renderPanel(); else { syncFilters(); refreshData(); }
});
load();
