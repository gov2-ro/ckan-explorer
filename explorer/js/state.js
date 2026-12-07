// Pure helpers: URL state, filters, Romanian texts. No DOM access, so that node can import this file.

export const PAGE_SIZE = 100;
export const MAX_COLS = 100;          // the grid shows this many columns at most
export const OPS = ['eq', 'gt', 'lt', 'contains'];
const SUFFIX = { eq: '', gt: '__gt', lt: '__lt', contains: '__contains' };
const TABS = ['date', 'coloane', 'api', 'sql'];

// ---------------------------------------------------------------- table page state
// URL: ?id=<rid>/<sheet>/<table>&col=v&col__gt=v&_sort=-col&_offset=100&_tab=coloane
// The first `id` is the table. A later `id` is a filter on a column that is called "id".

export function parseTableQuery(search) {
  const p = new URLSearchParams(search);
  const st = { id: '', filters: [], sort: '', offset: 0, tab: 'date' };
  let seenId = false;
  for (const [k, v] of p) {
    if (k === 'id' && !seenId) { st.id = v; seenId = true; continue; }
    if (k === '_sort') { st.sort = v; continue; }
    if (k === '_offset') { const n = parseInt(v, 10); st.offset = n > 0 ? n : 0; continue; }
    if (k === '_tab') { st.tab = TABS.includes(v) ? v : 'date'; continue; }
    if (k.startsWith('_')) continue;
    let col = k, op = 'eq';
    for (const o of ['gt', 'lt', 'contains']) {
      if (k.endsWith(SUFFIX[o]) && k.length > SUFFIX[o].length) { col = k.slice(0, -SUFFIX[o].length); op = o; break; }
    }
    if (v !== '') st.filters.push({ col, op, value: v });
  }
  return st;
}

export function buildTableQuery(st) {
  const p = new URLSearchParams();
  for (const [k, v] of filtersToParams(st.filters)) p.append(k, v);
  if (st.sort) p.append('_sort', st.sort);
  if (st.offset > 0) p.append('_offset', String(st.offset));
  if (st.tab && st.tab !== 'date') p.append('_tab', st.tab);
  const rest = p.toString();
  return `id=${encodeURIComponent(st.id).replace(/%2F/g, '/')}${rest ? '&' + rest : ''}`;     // keep the slashes of the table id readable
}

// Filters to API parameters: [[key, value], ...]. An empty value gives no parameter.
export function filtersToParams(filters) {
  const out = [];
  for (const f of filters) {
    if (f.value === '' || f.value == null || !OPS.includes(f.op)) continue;
    out.push([f.col + SUFFIX[f.op], String(f.value)]);
  }
  return out;
}

// `_columns` parameter for the grid of a wide table; no parameter when all columns fit.
export function columnsParam(cols, max = MAX_COLS) {
  return cols.length > max ? [['_columns', cols.slice(0, max).map((c) => c.name).join(',')]] : [];
}

export function rowsUrl(st, extra = []) {
  const p = new URLSearchParams(filtersToParams(st.filters));
  if (st.sort) p.set('_sort', st.sort);
  for (const [k, v] of extra) p.set(k, v);
  const q = p.toString();
  return `/v1/tables/${st.id}/rows${q ? '?' + q : ''}`;
}

// ---------------------------------------------------------------- search page state
export function parseSearchQuery(search) {
  const p = new URLSearchParams(search);
  const tab = ['seturi', 'tabele', 'coloane'].includes(p.get('tab')) ? p.get('tab') : 'seturi';
  const off = parseInt(p.get('offset') || '0', 10);
  return { q: p.get('q') || '', tab, org: p.get('org') || '', col: p.get('col') || '', safe: p.get('sigur') === '1', offset: off > 0 ? off : 0 };
}

export function buildSearchQuery(st) {
  const p = new URLSearchParams();
  if (st.q) p.set('q', st.q);
  if (st.tab && st.tab !== 'seturi') p.set('tab', st.tab);
  if (st.org) p.set('org', st.org);
  if (st.col) p.set('col', st.col);
  if (st.safe) p.set('sigur', '1');
  if (st.offset > 0) p.set('offset', String(st.offset));
  return p.toString();
}

// ---------------------------------------------------------------- column kinds
export function columnKind(type) {
  if (type === 'BIGINT' || type === 'DOUBLE') return 'number';
  if (type === 'BOOLEAN') return 'boolean';
  if (type === 'DATE' || type === 'TIMESTAMP') return 'date';
  return 'text';       // VARCHAR: the filter is "contains"
}

// ---------------------------------------------------------------- display
const TS = /^(\d{4}-\d\d-\d\d)T(\d\d:\d\d:\d\d)(\.\d+)?$/;

export function fmtCell(v) {
  if (v === null || v === undefined) return '';
  if (typeof v === 'string') { const m = TS.exec(v); return m ? `${m[1]} ${m[2]}` : v; }
  return String(v);      // numbers as they are: no thousands separator
}

export function safeHttps(url) {
  return typeof url === 'string' && url.startsWith('https://') ? url : '';
}

export function confidenceInfo(c) {
  const n = Number(c);
  return n >= 0.7 ? { tone: 'success', word: 'sigur' } : { tone: 'warning', word: 'de verificat' };
}

export const ISSUE_TEXT = {
  title_rows: 'Fișierul are rânduri de titlu deasupra antetului.',
  blank_header_cells: 'Unele celule din antet sunt goale.',
  merged_header: 'Antetul are celule îmbinate.',
  notes_below: 'Sub tabel sunt note sau text explicativ.',
  totals_row: 'Tabelul are un rând de total.',
  empty_columns: 'Tabelul are coloane goale.',
  multi_row_header: 'Antetul are mai multe rânduri.',
  single_row: 'Tabelul are un singur rând de date.',
  transposed: 'Tabelul este întors: antetul este pe prima coloană.',
  two_column_dictionary: 'Tabelul are două coloane: un nume și o valoare.',
  float_header_names: 'Numele coloanelor arată ca niște numere zecimale.',
  years_as_columns: 'Anii sunt coloane.',
  no_header: 'Tabelul nu are antet. Parserul a numit coloanele.',
  section_rows: 'Tabelul are rânduri de secțiune.',
  ambiguous_number: 'Unele numere au un format neclar (virgulă sau punct).',
};

export function issueText(code) {
  return Object.prototype.hasOwnProperty.call(ISSUE_TEXT, code) ? ISSUE_TEXT[code] : String(code);
}

export const STATUS_TEXT = {
  ok: 'are tabele',
  no_table: 'nu are tabel',
  error: 'eroare la citire',
  skipped_large: 'fișier prea mare (amânat)',
};

export function statusText(status) {
  if (!status) return 'neprocesat';
  return Object.prototype.hasOwnProperty.call(STATUS_TEXT, status) ? STATUS_TEXT[status] : String(status);
}

// A count in running text, with the Romanian thousands separator: 14580 gives "14.580".
export function fmtInt(n) {
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, '.');
}

// "1 tabel", "2 tabele"
export function plural(n, one, many) { return `${fmtInt(n)} ${n === 1 ? one : many}`; }

// A cell with more text than this gets a title and can expand on a click.
export const LONG_CELL = 30;

export function citation(src, title, today) {
  const parts = [title, 'data.gov.ro'];
  if (src.resource_url) parts.push(src.resource_url);
  if (src.dataset_url) parts.push(src.dataset_url);
  if (src.licence) parts.push(`Licență: ${src.licence}`);
  if (src.parsed_at) parts.push(`Tabel extras la ${String(src.parsed_at).slice(0, 10)}`);
  parts.push(`Accesat la ${today}`);
  return parts.join('. ');
}
