// Tests for the pure helpers of the explorer. Run: node --test tests/
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  parseTableQuery, buildTableQuery, filtersToParams, rowsUrl, issueText, ISSUE_TEXT, statusText, fmtCell, safeHttps,
  parseSearchQuery, buildSearchQuery, fmtInt, plural, columnsParam, columnKind, MAX_COLS, LONG_CELL,
  tierParam, tierInfo, kindText, seriesLine, periodSourceText, memberIssueText,
} from '../explorer/js/state.js';

const RID = '280d52b6-4c5e-489d-9b48-3dd8961f56e0';

test('query state round trip', () => {
  const st = {
    id: `${RID}/0/0`, sort: '-an', offset: 200, tab: 'api',
    filters: [{ col: 'judet_pj', op: 'eq', value: 'CJ' }, { col: 'an', op: 'gt', value: '2020' }, { col: 'an', op: 'lt', value: '2025' },
      { col: 'denumire', op: 'contains', value: 'Eminescu & fiii' }],
  };
  const q = buildTableQuery(st);
  assert.ok(q.startsWith(`id=${RID}/0/0&`));      // the slashes of the id stay readable
  assert.deepEqual(parseTableQuery('?' + q), st);
  // defaults, and a column called "id" next to the table id
  assert.deepEqual(parseTableQuery(`?id=${RID}/0/0`), { id: `${RID}/0/0`, filters: [], sort: '', offset: 0, tab: 'date' });
  const withId = { id: `${RID}/0/0`, sort: '', offset: 0, tab: 'date', filters: [{ col: 'id', op: 'eq', value: '7' }] };
  assert.deepEqual(parseTableQuery('?' + buildTableQuery(withId)), withId);
  // bad values fall back; empty filter values are dropped
  assert.equal(parseTableQuery(`?id=${RID}/0/0&_offset=-5&_tab=zzz&an=`).offset, 0);
  assert.equal(parseTableQuery(`?id=${RID}/0/0&_tab=zzz&an=`).tab, 'date');
  assert.deepEqual(parseTableQuery(`?id=${RID}/0/0&an=`).filters, []);
  // search state
  const s = { q: 'școală', tab: 'tabele', org: 'ministerul', col: 'cui', tier: 'A', offset: 40 };
  assert.deepEqual(parseSearchQuery('?' + buildSearchQuery(s)), s);
  assert.deepEqual(parseSearchQuery(''), { q: '', tab: 'seturi', org: '', col: '', tier: 'AB', offset: 0 });
  assert.equal(parseSearchQuery('?nivel=zzz').tier, 'AB');
  assert.ok(!buildSearchQuery({ q: 'x', tab: 'seturi', org: '', col: '', tier: 'AB', offset: 0 }).includes('nivel'));
});

test('filters to API parameters', () => {
  const f = [{ col: 'cui', op: 'eq', value: '100' }, { col: 'valoare', op: 'gt', value: '5' }, { col: 'valoare', op: 'lt', value: '9' },
    { col: 'firma', op: 'contains', value: 'srl' }, { col: 'x', op: 'eq', value: '' }, { col: 'y', op: 'nope', value: '1' }];
  assert.deepEqual(filtersToParams(f), [['cui', '100'], ['valoare__gt', '5'], ['valoare__lt', '9'], ['firma__contains', 'srl']]);
  const url = rowsUrl({ id: `${RID}/0/0`, filters: f.slice(0, 2), sort: '-cui' }, [['_limit', '100'], ['_offset', '0']]);
  assert.equal(url, `/v1/tables/${RID}/0/0/rows?cui=100&valoare__gt=5&_sort=-cui&_limit=100&_offset=0`);
});

test('issue codes have Romanian text, unknown code falls back', () => {
  const codes = ['title_rows', 'blank_header_cells', 'merged_header', 'notes_below', 'totals_row', 'empty_columns', 'multi_row_header', 'single_row',
    'transposed', 'two_column_dictionary', 'float_header_names', 'years_as_columns', 'no_header', 'section_rows', 'ambiguous_number'];
  for (const c of codes) { assert.ok(ISSUE_TEXT[c], c); assert.notEqual(issueText(c), c); }
  assert.equal(issueText('new_code'), 'new_code');
  assert.equal(issueText('constructor'), 'constructor');       // no prototype lookup
  assert.equal(statusText('ok'), 'are tabele');
  assert.equal(statusText('skipped_large'), 'fișier prea mare (amânat)');
  assert.equal(statusText('weird'), 'weird');
});

test('cells and links', () => {
  assert.equal(fmtCell(1234567), '1234567');
  assert.equal(fmtCell(5.5), '5.5');
  assert.equal(fmtCell(null), '');
  assert.equal(fmtCell('2024-05-06T07:08:09'), '2024-05-06 07:08:09');
  assert.equal(fmtCell('2024-05-06T07:08:09.123456'), '2024-05-06 07:08:09');
  assert.equal(fmtCell('text'), 'text');
  assert.equal(safeHttps('https://data.gov.ro/x'), 'https://data.gov.ro/x');
  assert.equal(safeHttps('javascript:alert(1)'), '');
  assert.equal(safeHttps('http://data.gov.ro'), '');
});

test('column cap for wide tables', () => {
  const many = Array.from({ length: 16373 }, (_, i) => ({ name: `c${i}`, type: 'VARCHAR' }));
  const p = columnsParam(many);
  assert.equal(p.length, 1);
  assert.equal(p[0][0], '_columns');
  assert.equal(p[0][1].split(',').length, MAX_COLS);
  assert.equal(p[0][1].split(',')[99], 'c99');
  assert.deepEqual(columnsParam(many.slice(0, MAX_COLS)), []);          // exactly 100 columns: no parameter
  const url = rowsUrl({ id: `${RID}/0/0`, filters: [], sort: '' }, [['_limit', '100'], ...p]);
  assert.ok(url.includes('_columns=c0%2Cc1%2C'));
});

test('counts in text have the Romanian thousands separator', () => {
  assert.equal(fmtInt(14580), '14.580');
  assert.equal(fmtInt(999), '999');
  assert.equal(fmtInt(1000), '1.000');
  assert.equal(fmtInt(8490123), '8.490.123');
  assert.equal(fmtInt(0), '0');
  assert.equal(plural(18022, 'rând', 'rânduri'), '18.022 rânduri');
  assert.equal(plural(1, 'tabel', 'tabele'), '1 tabel');
  assert.equal(fmtCell(18022), '18022');                                // cell values stay as they are
});

test('date columns and date filters', () => {
  assert.equal(columnKind('DATE'), 'date');
  assert.equal(columnKind('TIMESTAMP'), 'date');
  assert.equal(columnKind('VARCHAR'), 'text');
  assert.equal(columnKind('BIGINT'), 'number');
  const f = [{ col: 'data', op: 'gt', value: '2024-01-01' }, { col: 'data', op: 'lt', value: '2024-12-31' }];
  assert.deepEqual(filtersToParams(f), [['data__gt', '2024-01-01'], ['data__lt', '2024-12-31']]);
  const st = { id: `${RID}/0/0`, sort: '', offset: 0, tab: 'date', filters: f };
  assert.deepEqual(parseTableQuery('?' + buildTableQuery(st)), st);
  assert.ok(LONG_CELL > 0);
});

test('tiers, kinds and series text', () => {
  assert.equal(tierParam('AB'), 'A,B');
  assert.equal(tierParam('A'), 'A');
  assert.equal(tierParam('ABC'), 'A,B,C');
  assert.equal(tierInfo('A').tone, 'success');
  assert.equal(tierInfo('B').tone, 'warning');
  assert.equal(tierInfo(null), null);
  assert.equal(kindText('lookup'), 'listă de coduri');
  assert.equal(kindText('constructor'), '');                            // no prototype lookup
  assert.equal(memberIssueText({ duplicate_of: 'a/0/0', issues: ['repeated_content'] }), 'duplicat, conținut repetat');
  assert.equal(memberIssueText({ duplicate_of: null, issues: ['duplicate_period', 'x'] }), 'perioadă repetată, x');
  assert.equal(seriesLine({ members: 12, first_period: '2024-01', last_period: '2024-12' }), 'Seria: 12 fișiere, 2024-01 – 2024-12');
  assert.equal(seriesLine({ members: 1, first_period: '2024', last_period: '2024' }), 'Seria: 1 fișier, 2024');
  assert.equal(seriesLine({ members: 2, first_period: null, last_period: null }), 'Seria: 2 fișiere');
  assert.equal(periodSourceText('created'), 'data încărcării (nesigur)');
  assert.equal(periodSourceText('toString'), 'toString');
  const url = rowsUrl({ id: '7', filters: [{ col: 'period', op: 'gt', value: '2024-02' }], sort: '-period' }, [['_limit', '100']], 'series');
  assert.equal(url, '/v1/series/7/rows?period__gt=2024-02&_sort=-period&_limit=100');
});

test('totals switch in the URL and in the rows URL', () => {
  const st = { id: `${RID}/0/0`, sort: '', offset: 0, tab: 'date', filters: [], totals: 'exclude' };
  const q = buildTableQuery(st);
  assert.ok(q.includes('_totals=exclude'));
  assert.deepEqual(parseTableQuery('?' + q), st);
  assert.equal(parseTableQuery(`?id=${RID}/0/0&_totals=include`).totals, undefined);       // default: totals rows are shown
  assert.equal(parseTableQuery(`?id=${RID}/0/0&_totals=zzz`).totals, undefined);
  assert.ok(!buildTableQuery(Object.assign({}, st, { totals: '' })).includes('_totals'));
  assert.equal(rowsUrl(st, [['_limit', '5']]), `/v1/tables/${RID}/0/0/rows?_totals=exclude&_limit=5`);
});
