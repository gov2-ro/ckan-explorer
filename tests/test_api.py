"""Tests for api.py. They build a tiny parsed folder in a temp dir. They skip when fastapi, duckdb, mcp or httpx is missing."""
import importlib.util, json, os, sys, tempfile, unittest

try:
    import duckdb, fastapi, httpx, mcp  # noqa: F401
    from fastapi.testclient import TestClient
    HAVE = True
except ImportError:
    HAVE = False

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RID, RID2 = '11111111-1111-1111-1111-111111111111', '22222222-2222-2222-2222-222222222222'
TID = RID + '/0/0'
RID7, RID8 = '77777777-7777-7777-7777-777777777777', '88888888-8888-8888-8888-888888888888'
VIEW = 't_11111111_1111_1111_1111_111111111111_s0_t0'
SCHEMA = """
create table resources(resource_id varchar primary key, package_id varchar, organization varchar, declared_format varchar,
  real_format varchar, bytes bigint, sha256 varchar, status varchar, error varchar, parser_version integer, parsed_at varchar);
create table tables(table_id varchar primary key, resource_id varchar, sheet_index integer, sheet_name varchar, table_index integer,
  header_first integer, header_last integer, data_rows bigint, columns integer, confidence double, issues varchar[], reasons varchar[],
  notes varchar, parquet_path varchar);
create table columns(table_id varchar, position integer, source_text varchar, name varchar, type varchar, empty_share double);
create table datapusher(resource_id varchar, table_id varchar, datapusher_fields varchar[], our_header varchar[], equal boolean, jaccard double);
"""


def load_api():
    spec = importlib.util.spec_from_file_location('api', os.path.join(ROOT, 'api.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def make_fixture(d):
    parsed = os.path.join(d, 'parsed')
    os.makedirs(os.path.join(parsed, 'tables', RID))
    os.makedirs(os.path.join(parsed, 'tables', RID2))
    con = duckdb.connect(os.path.join(parsed, 'catalog.duckdb'))
    con.execute(SCHEMA)
    con.execute("copy (select * from (values ('Alfa SRL', 100, 5.5), ('Beta SA', 200, 6.5), ('Gama SRL', 300, NULL)) v(firma, cui, valoare)) "
                "to '%s' (format parquet)" % os.path.join(parsed, 'tables', RID, '0-0.parquet'))
    con.execute("copy (select * from (values ('Cluj', 1, date '2024-01-10', timestamp '2024-01-10 08:00:00'), ('Iasi', 2, date '2024-03-05', timestamp '2024-03-05 09:30:00')) v(judet, an, data, ts)) to '%s' (format parquet)" % os.path.join(parsed, 'tables', RID2, '0-0.parquet'))
    con.execute("insert into resources values (?,?,?,?,?,?,?,?,?,?,?)", [RID, 'p1', 'org-a', 'CSV', 'text', 10, 'x', 'ok', None, 1, '2026-12-07T10:00:00+00:00'])
    con.execute("insert into resources values (?,?,?,?,?,?,?,?,?,?,?)", [RID2, 'p2', 'org-b', 'XLSX', 'xlsx', 10, 'y', 'ok', None, 1, '2026-12-07T10:00:00+00:00'])
    con.execute("insert into tables values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [TID, RID, 0, 'csv', 0, 0, 0, 3, 3, 0.9, ['totals_row'], [], '', 'tables/%s/0-0.parquet' % RID])
    con.execute("insert into tables values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [RID2 + '/0/0', RID2, 0, 'Foaie1', 0, 0, 0, 2, 2, 0.5, [], ['sparse'], '', 'tables/%s/0-0.parquet' % RID2])
    for tid, cols in ((TID, [('Firma', 'firma', 'VARCHAR'), ('CUI', 'cui', 'BIGINT'), ('Valoare', 'valoare', 'DOUBLE')]),
                      (RID2 + '/0/0', [('Judet', 'judet', 'VARCHAR'), ('An', 'an', 'BIGINT'), ('Data', 'data', 'DATE'), ('Ts', 'ts', 'TIMESTAMP')])):
        for i, (s, n, t) in enumerate(cols, 1):
            con.execute('insert into columns values (?,?,?,?,?,?)', [tid, i, s, n, t, 0.0])
    con.close()
    cat = os.path.join(d, 'datasets.jsonl')
    with open(cat, 'w') as fh:
        for pid, name, title, org, res in (('p1', 'firme', 'Lista firme', 'org-a', RID), ('p2', 'judete', 'Judete', 'org-b', RID2)):
            fh.write(json.dumps({'id': pid, 'name': name, 'title': title, 'license_title': 'OGL-ROU-1.0', 'notes': 'n', 'metadata_modified': '2026-01-01',
                                 'organization': {'name': org, 'title': org.upper()},
                                 'resources': [{'id': res, 'name': 'f.csv', 'url': 'https://data.gov.ro/dataset/%s/resource/%s/download/f.csv' % (pid, res), 'format': 'CSV'}]}) + '\n')
    return parsed, cat


@unittest.skipUnless(HAVE, 'fastapi, duckdb, mcp or httpx missing')
class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        parsed, cat = make_fixture(cls.tmp.name)
        cls.mod = load_api()
        cls.client = TestClient(cls.mod.create_app(parsed, cat, allowed_hosts=['testserver']))
        cls.client.__enter__()          # runs the lifespan (MCP session manager)

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        cls.tmp.cleanup()

    def rows(self, query='', table=TID):
        return self.client.get('/v1/tables/%s/rows%s' % (table, query))

    def test_tables_search_by_column_name(self):
        r = self.client.get('/v1/tables?column=cui').json()
        self.assertEqual([t['table_id'] for t in r['items']], [TID])
        r = self.client.get('/v1/tables?q=judet').json()
        self.assertEqual(r['total'], 1)
        self.assertEqual(self.client.get('/v1/tables?min_confidence=0.8').json()['total'], 1)
        self.assertEqual(self.client.get('/v1/columns?q=cui').json()['items'][0]['table_id'], TID)

    def test_rows_filter_sort_limit(self):
        r = self.rows('?cui__gt=100&_sort=-cui&_limit=1').json()
        self.assertEqual(r['total'], 2)
        self.assertEqual(r['rows'], [['Gama SRL', 300, None]])
        r = self.rows('?firma__contains=srl&_sort=cui').json()
        self.assertEqual([x[1] for x in r['rows']], [100, 300])
        self.assertEqual(self.rows('?cui=200').json()['rows'][0][0], 'Beta SA')
        self.assertEqual(self.rows('?cui__lt=300&_offset=1').json()['rows'][0][1], 200)

    def test_rows_rejects_unknown_column(self):
        self.assertEqual(self.rows('?nope=1').status_code, 400)
        self.assertEqual(self.rows('?_sort=nope').status_code, 400)
        self.assertEqual(self.rows('?cui=abc').status_code, 400)
        self.assertEqual(self.rows('?firma%22%20or%201=1--=x').status_code, 400)
        self.assertEqual(self.rows('?firma=%22%20or%201=1').json()['total'], 0)   # a value is a parameter, never SQL
        self.assertEqual(self.rows('?_limit=5000').status_code, 400)
        self.assertEqual(self.rows(table=RID + '/9/9').status_code, 404)

    def test_rows_csv_format(self):
        r = self.rows('?_format=csv&_sort=cui&_limit=2')
        self.assertTrue(r.headers['content-type'].startswith('text/csv'))
        self.assertEqual(r.text.splitlines()[:2], ['firma,cui,valoare', 'Alfa SRL,100,5.5'])
        self.assertEqual(r.headers['x-licence'], 'OGL-ROU-1.0')

    def test_rows_columns_param(self):
        r = self.rows('?_columns=cui,firma&_sort=cui').json()
        self.assertEqual(r['columns'], ['cui', 'firma'])           # the order of the request
        self.assertEqual(r['rows'][0], [100, 'Alfa SRL'])
        self.assertEqual(self.rows('?_columns=cui&cui__gt=100').json()['rows'], [[200], [300]])    # a filter on a column that is not returned
        r = self.rows('?_columns=firma&_format=csv&_sort=cui&_limit=1')
        self.assertEqual(r.text.splitlines(), ['firma', 'Alfa SRL'])
        self.assertEqual(self.rows('?_columns=cui,nope').status_code, 400)
        self.assertEqual(self.rows('?_columns=cui%22%20from%20x--').status_code, 400)
        self.assertEqual(len(self.rows('?_columns=').json()['columns']), 3)

    def test_rows_date_compare(self):
        t = RID2 + '/0/0'
        self.assertEqual(self.rows('?data__gt=2024-02-01', t).json()['rows'][0][0], 'Iasi')
        self.assertEqual(self.rows('?data__lt=2024-02-01', t).json()['rows'][0][0], 'Cluj')
        self.assertEqual(self.rows('?data__gt=2024-01-10&data__lt=2024-03-05', t).json()['total'], 0)    # both bounds are exclusive
        self.assertEqual(self.rows('?ts__gt=2024-01-10&ts__lt=2024-02-01', t).json()['total'], 1)
        self.assertEqual(self.rows('?ts__gt=2024-03-05T09:00:00', t).json()['total'], 1)

    def test_sql_select_on_view(self):
        r = self.client.post('/v1/sql', json={'sql': 'select count(*) as n from %s' % VIEW}).json()
        self.assertEqual(r['rows'], [[3]])
        r = self.client.post('/v1/sql', json={'sql': 'with a as (select * from %s) select sum(cui) from a;' % VIEW}).json()
        self.assertEqual(r['rows'], [[600]])
        self.assertEqual(r['source'][0]['table_id'], TID)
        detail = self.client.get('/v1/tables/' + TID).json()
        self.assertEqual(detail['view'], VIEW)

    def test_sql_rejects_write_and_multiple_statements(self):
        for sql in ('create table x as select 1', 'select 1; select 2', 'drop view %s' % VIEW, "copy (select 1) to '/tmp/x.csv'",
                    'set enable_external_access=true', 'insert into %s values (1,1,1)' % VIEW):
            self.assertEqual(self.client.post('/v1/sql', json={'sql': sql}).status_code, 400, sql)

    def test_sql_cannot_read_outside_tables(self):
        for sql in ("select * from read_csv('/etc/passwd')", "select * from read_parquet('/etc/hosts')", "select * from glob('/*')"):
            r = self.client.post('/v1/sql', json={'sql': sql})
            self.assertEqual(r.status_code, 400, sql)
            self.assertIn('disabled', r.json()['error'])

    def test_answer_has_source_block(self):
        for url in ('/v1/tables', '/v1/tables/' + TID, '/v1/tables/%s/rows' % TID, '/v1/resources/' + RID, '/v1/datasets/firme'):
            s = self.client.get(url).json()
            s = s['items'][0]['source'] if 'items' in s else s['source']
            self.assertEqual(s['licence'], 'OGL-ROU-1.0', url)
            self.assertIn('https://data.gov.ro/dataset/', s['dataset_url'])
            if 'datasets' not in url:
                self.assertEqual(s['parser_version'], 1)
        s = self.rows().json()['source']
        self.assertEqual(s['confidence'], 0.9)
        self.assertIn(RID, s['resource_url'])
        self.assertEqual(self.client.get('/v1/health').json()['tables'], 2)

    def test_explorer_pages_served_with_csp(self):
        for path in ('/', '/dataset.html', '/table.html', '/series.html', '/sql.html', '/css/explorer.css', '/js/state.js', '/assets/gov2/gov2.css'):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200, path)
            csp = r.headers['content-security-policy']
            self.assertIn("default-src 'self'", csp)
            self.assertIn("script-src 'self'", csp)
            self.assertIn("frame-ancestors 'none'", csp)
            self.assertEqual(r.headers['x-content-type-options'], 'nosniff')
            self.assertEqual(r.headers['referrer-policy'], 'same-origin')
        html = self.client.get('/').text
        self.assertNotIn('style=', html)
        self.assertNotIn('<script>', html)
        self.assertEqual(self.client.get('/v1/health').status_code, 200)       # the mount does not hide a route

    def test_docs_has_no_csp(self):
        for path in ('/docs', '/openapi.json', '/v1/health', '/v1/organizations'):
            self.assertNotIn('content-security-policy', self.client.get(path).headers, path)

    def test_organizations_endpoint(self):
        r = self.client.get('/v1/organizations').json()
        self.assertEqual(r['total'], 2)
        self.assertEqual(sorted(o['slug'] for o in r['items']), ['org-a', 'org-b'])
        self.assertEqual(r['items'][0]['tables'], 1)
        self.assertEqual(r['items'][0]['datasets'], 1)
        self.assertEqual(self.client.get('/v1/tables?org=org-a').json()['total'], 1)

    def test_tables_items_have_column_names(self):
        items = {t['table_id']: t for t in self.client.get('/v1/tables').json()['items']}
        self.assertEqual(items[TID]['column_names'], ['firma', 'cui', 'valoare'])
        self.assertEqual(items[RID2 + '/0/0']['column_names'], ['judet', 'an', 'data', 'ts'])

    def test_title_match_ranks_first(self):
        # "u": table 1 matches by its column "cui" (confidence 0.9); table 2 matches by its title "Judete" (0.5).
        items = self.client.get('/v1/tables?q=u').json()['items']
        self.assertEqual([t['table_id'] for t in items], [RID2 + '/0/0', TID])      # the title match comes before the higher confidence
        names = [d['name'] for d in self.client.get('/v1/datasets?q=u').json()['items']]
        self.assertEqual(names, ['judete'])

    def test_column_values_top_counts_and_range(self):
        u = '/v1/tables/%s/columns/%%s/values' % TID
        r = self.client.get(u % 'cui').json()
        self.assertEqual((r['rows'], r['non_null'], r['distinct'], r['min'], r['max']), (3, 3, 3, 100, 300))
        r = self.client.get(u % 'valoare').json()
        self.assertEqual((r['rows'], r['non_null'], r['min'], r['max']), (3, 2, 5.5, 6.5))
        r = self.client.get(u % 'firma' + '?q=SRL&limit=1').json()
        self.assertEqual(r['distinct'], 3)
        self.assertEqual(len(r['values']), 1)
        self.assertNotIn('min', r)
        self.assertEqual(self.client.get(u % 'firma' + '?q=srl').json()['values'], [{'value': 'Alfa SRL', 'count': 1}, {'value': 'Gama SRL', 'count': 1}])

    def test_api_works_without_enrich_db(self):
        h = self.client.get('/v1/health').json()
        self.assertFalse(h['enriched'])
        self.assertEqual(h['series'], 0)
        t = self.client.get('/v1/tables/' + TID).json()
        self.assertEqual((t['kind'], t['tier'], t['series_id'], t['translation_of'], t['series']), (None, None, None, None, None))
        self.assertEqual(self.client.get('/v1/series').json()['total'], 0)
        self.assertEqual(self.client.get('/v1/series/1').status_code, 404)
        self.assertEqual(self.client.get('/v1/series/1/rows').status_code, 404)
        self.assertEqual(self.client.get('/v1/tables?tier=A').json()['total'], 0)
        self.assertEqual(self.client.get('/v1/tables?tier=Z').status_code, 400)
        self.assertEqual(self.client.post('/v1/sql', json={'sql': 'select count(*) from s_1'}).status_code, 400)

    def test_column_values_rejects_unknown_column(self):
        u = '/v1/tables/%s/columns/%%s/values' % TID
        self.assertEqual(self.client.get(u % 'nope').status_code, 404)
        self.assertEqual(self.client.get(u % 'firma%22%20or%201=1').status_code, 404)
        self.assertEqual(self.client.get(u % 'firma' + '?limit=9999').status_code, 400)
        self.assertEqual(self.client.get('/v1/tables/%s/9/9/columns/firma/values' % RID).status_code, 404)


SK = 'a1b2c3d4e5'


def add_p12b2(parsed, d, con_en):
    """P12b2 fixture. A third file of the series (same period 2024-01 as the first, same rows, newer dataset) and two tables with one title."""
    RID5 = '55555555-5555-5555-5555-555555555555'
    con = duckdb.connect(os.path.join(parsed, 'catalog.duckdb'))
    for rid, pkg, sheet, note in ((RID5, 'p5', 'S', ''), (RID7, 'p7', 'Iulie', 'Valori in lei'), (RID8, 'p8', 'August', '')):
        os.makedirs(os.path.join(parsed, 'tables', rid))
        con.execute("insert into resources values (?,?,?,?,?,?,?,?,?,?,?)", [rid, pkg, 'org-s', 'XLS', 'xls', 10, 'z', 'ok', None, 1, '2026-12-07T10:00:00+00:00'])
        con.execute("insert into tables values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [rid + '/0/0', rid, 0, sheet, 0, 0, 0, 2, 3, 0.9, [], [], note, 'tables/%s/0-0.parquet' % rid])
    con.execute("copy (select * from (values ('Alfa', 100, 1.5, false), ('Beta', 200, 2.5, true), ('Eps', 500, 9.0, false)) v(firma, cui, valoare, _total)) to '%s' (format parquet)" % os.path.join(parsed, 'tables', RID5, '0-0.parquet'))
    con.execute("copy (select * from (values ('Cluj', 5, 'RON'), ('Iasi', 6, 'EUR')) v(judet, suma, moneda)) to '%s' (format parquet)" % os.path.join(parsed, 'tables', RID7, '0-0.parquet'))
    con.execute("copy (select * from (values ('Iasi', 7, 3)) v(judet, suma, paturi)) to '%s' (format parquet)" % os.path.join(parsed, 'tables', RID8, '0-0.parquet'))
    for rid, cols in ((RID5, [('Firma', 'firma', 'VARCHAR'), ('CUI', 'cui', 'BIGINT'), ('Valoare', 'valoare', 'DOUBLE')]),
                      (RID7, [('Judet', 'judet', 'VARCHAR'), ('Suma', 'suma', 'BIGINT'), ('Moneda', 'moneda', 'VARCHAR')]), (RID8, [('Judet', 'judet', 'VARCHAR'), ('Suma %', 'suma', 'BIGINT'), ('Paturi', 'paturi', 'BIGINT')])):
        for i, (sx, n, t) in enumerate(cols, 1):
            con.execute('insert into columns values (?,?,?,?,?,?)', [rid + '/0/0', i, sx, n, t, 0.0])
    con.close()
    with open(os.path.join(d, 'datasets.jsonl'), 'a') as fh:
        for pid, rid, title, mod, rname in (('p5', RID5, 'Plati p5', '2026-06-01', 'f5.xls'), ('p7', RID7, 'Raport lunar', '2026-01-01', 'iulie.xlsx'), ('p8', RID8, 'Raport lunar', '2026-01-01', 'PATURI IN SPITALE.xlsx')):
            fh.write(json.dumps({'id': pid, 'name': 'd-' + pid, 'title': title, 'license_title': 'OGL-ROU-1.0', 'notes': '', 'metadata_modified': mod,
                                 'organization': {'name': 'org-s', 'title': 'ORG-S'},
                                 'resources': [{'id': rid, 'name': rname, 'url': 'https://data.gov.ro/dataset/%s/resource/%s/download/%s' % (pid, rid, rname), 'format': 'XLS'}]}) + '\n')
    for rid in (RID5, RID7, RID8):
        con_en.execute('insert into table_class values (?,?,?,?,?,?)', [rid + '/0/0', 'data', 'A', ['x'], None, 'ro'])
    con_en.execute("update series set members = 3, dup_periods = 2 where series_id = ?", [SK])
    con_en.execute("insert into series_members values (?,?,'2024-01','resource_name',[],true,NULL,'h3')", [SK, RID5 + '/0/0'])
    for c, b in (('denumire', 'firma'), ('cui', 'cui'), ('valoare', 'valoare'), ('nota', None)):
        con_en.execute('insert into series_columns values (?,?,?,?,1.0)', [SK, c, RID5 + '/0/0', b])


RID9 = '99999999-9999-9999-9999-999999999999'
RID10, RID11, RID12 = ('10101010-1010-1010-1010-101010101010', '11111111-aaaa-1111-1111-111111111111', '12121212-1212-1212-1212-121212121212')
ANPIS = 'Agenția Națională pentru Plăți și Inspecție Socială'


def add_p12b3(parsed, d, con_en):
    """P12b3 fixture on top of p12b2: a table of an organization with a long name (acronym ANPIS), and three more files of the series with their own file names."""
    con = duckdb.connect(os.path.join(parsed, 'catalog.duckdb'))
    for rid, pkg, per, fname in ((RID9, 'p9', None, 'venit.xlsx'), (RID10, 'p10', '2024-03', 'Plati martie.xlsx'), (RID11, 'p11', '2024-04', 'Alte plati aprilie.xlsx'), (RID12, 'p12', '2024-05', 'Alte plati mai.xlsx')):
        os.makedirs(os.path.join(parsed, 'tables', rid))
        con.execute("insert into resources values (?,?,?,?,?,?,?,?,?,?,?)", [rid, pkg, 'org-s', 'XLS', 'xls', 10, 'z', 'ok', None, 1, '2026-12-07T10:00:00+00:00'])
        con.execute("insert into tables values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [rid + '/0/0', rid, 0, 'S', 0, 0, 0, 2, 3, 0.9, [], [], '', 'tables/%s/0-0.parquet' % rid])
        con.execute("copy (select * from (values ('Alfa', 100, 1.5, false), ('Beta', 200, 2.5, true)) v(firma, cui, valoare, _total)) to '%s' (format parquet)" % os.path.join(parsed, 'tables', rid, '0-0.parquet'))
        for i, (sx, n, t) in enumerate((('Firma', 'firma', 'VARCHAR'), ('CUI', 'cui', 'BIGINT'), ('Valoare', 'valoare', 'DOUBLE')), 1):
            con.execute('insert into columns values (?,?,?,?,?,?)', [rid + '/0/0', i, sx, n, t, 0.0])
        con_en.execute('insert into table_class values (?,?,?,?,?,?)', [rid + '/0/0', 'data', 'A', ['x'], None, 'ro'])
        if per:
            con_en.execute("insert into series_members values (?,?,?,'resource_name',[],true,NULL,?)", [SK, rid + '/0/0', per, 'h' + rid[:2]])
            for c, b in (('denumire', 'firma'), ('cui', 'cui'), ('valoare', 'valoare'), ('nota', None)):
                con_en.execute('insert into series_columns values (?,?,?,?,1.0)', [SK, c, rid + '/0/0', b])
    con.close()
    with open(os.path.join(d, 'datasets.jsonl'), 'a') as fh:
        for pid, rid, title, org, rname in (('p9', RID9, 'Venit minim de incluziune', ANPIS, 'venit.xlsx'), ('p10', RID10, 'Plati p10', 'ORG-S', 'Plati martie.xlsx'),
                                            ('p11', RID11, 'Plati p11', 'ORG-S', 'Alte plati aprilie.xlsx'), ('p12', RID12, 'Plati p12', 'ORG-S', 'Alte plati mai.xlsx')):
            fh.write(json.dumps({'id': pid, 'name': 'd-' + pid, 'title': title, 'license_title': 'OGL-ROU-1.0', 'notes': '', 'metadata_modified': '2026-01-01',
                                 'organization': {'name': org.lower()[:20], 'title': org},
                                 'resources': [{'id': rid, 'name': rname, 'url': 'https://data.gov.ro/dataset/%s/resource/%s/download/x.xls' % (pid, rid), 'format': 'XLS'}]}) + '\n')
    con_en.execute("update series set members = 6 where series_id = ?", [SK])


RID13 = '13131313-1313-1313-1313-131313131313'


def add_p12b4(parsed, d, con_en):
    """P12b4 fixture on top of p12b3: a file for the quarter 2024-Q3 with a row that the other files lack. The series then is a register (5 of 8 pairs of consecutive files count: dated, the same columns, 50% of the rows)."""
    con = duckdb.connect(os.path.join(parsed, 'catalog.duckdb'))
    os.makedirs(os.path.join(parsed, 'tables', RID13))
    con.execute("insert into resources values (?,?,?,?,?,?,?,?,?,?,?)", [RID13, 'p13', 'org-s', 'XLS', 'xls', 10, 'z', 'ok', None, 1, '2026-12-07T10:00:00+00:00'])
    con.execute("insert into tables values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [RID13 + '/0/0', RID13, 0, 'S', 0, 0, 0, 2, 3, 0.9, [], [], '', 'tables/%s/0-0.parquet' % RID13])
    con.execute("copy (select * from (values ('Zeta', 900, 9.5, false)) v(firma, cui, valoare, _total)) to '%s' (format parquet)" % os.path.join(parsed, 'tables', RID13, '0-0.parquet'))
    for i, (sx, n, t) in enumerate((('Firma', 'firma', 'VARCHAR'), ('CUI', 'cui', 'BIGINT'), ('Valoare', 'valoare', 'DOUBLE')), 1):
        con.execute('insert into columns values (?,?,?,?,?,?)', [RID13 + '/0/0', i, sx, n, t, 0.0])
    con.close()
    con_en.execute('insert into table_class values (?,?,?,?,?,?)', [RID13 + '/0/0', 'data', 'A', ['x'], None, 'ro'])
    con_en.execute("insert into series_members values (?,?,'2024-Q3','resource_name',[],true,NULL,'h13')", [SK, RID13 + '/0/0'])
    for c, b in (('denumire', 'firma'), ('cui', 'cui'), ('valoare', 'valoare'), ('nota', None)):
        con_en.execute('insert into series_columns values (?,?,?,?,1.0)', [SK, c, RID13 + '/0/0', b])
    for rid, pkg, per in (('14141414-1414-1414-1414-141414141414', 'p14', '2024-06'), ('15151515-1515-1515-1515-151515151515', 'p15', '2024-07')):      # two more dated files with the same rows: 5 of 8 pairs count (60% or more)
        os.makedirs(os.path.join(parsed, 'tables', rid))
        con = duckdb.connect(os.path.join(parsed, 'catalog.duckdb'))
        con.execute("insert into resources values (?,?,?,?,?,?,?,?,?,?,?)", [rid, pkg, 'org-s', 'XLS', 'xls', 10, 'z', 'ok', None, 1, '2026-12-07T10:00:00+00:00'])
        con.execute("insert into tables values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [rid + '/0/0', rid, 0, 'S', 0, 0, 0, 2, 3, 0.9, [], [], '', 'tables/%s/0-0.parquet' % rid])
        con.execute("copy (select * from (values ('Alfa', 100, 1.5, false), ('Beta', 200, 2.5, true)) v(firma, cui, valoare, _total)) to '%s' (format parquet)" % os.path.join(parsed, 'tables', rid, '0-0.parquet'))
        for i, (sx, n, t) in enumerate((('Firma', 'firma', 'VARCHAR'), ('CUI', 'cui', 'BIGINT'), ('Valoare', 'valoare', 'DOUBLE')), 1):
            con.execute('insert into columns values (?,?,?,?,?,?)', [rid + '/0/0', i, sx, n, t, 0.0])
        con.close()
        con_en.execute('insert into table_class values (?,?,?,?,?,?)', [rid + '/0/0', 'data', 'A', ['x'], None, 'ro'])
        con_en.execute("insert into series_members values (?,?,?,'resource_name',[],true,NULL,?)", [SK, rid + '/0/0', per, 'h' + rid[:2]])
        for c, b in (('denumire', 'firma'), ('cui', 'cui'), ('valoare', 'valoare'), ('nota', None)):
            con_en.execute('insert into series_columns values (?,?,?,?,1.0)', [SK, c, rid + '/0/0', b])
        with open(os.path.join(d, 'datasets.jsonl'), 'a') as fh:
            fh.write(json.dumps({'id': pkg, 'name': 'd-' + pkg, 'title': 'Plati ' + pkg, 'license_title': 'OGL-ROU-1.0', 'notes': '', 'metadata_modified': '2026-01-01',
                                 'organization': {'name': 'org-s', 'title': 'ORG-S'},
                                 'resources': [{'id': rid, 'name': 'f%s.xls' % pkg, 'url': 'https://data.gov.ro/dataset/%s/resource/%s/download/x.xls' % (pkg, rid), 'format': 'XLS'}]}) + '\n')
    con_en.execute("update series set members = 9, last_period = '2024-Q3' where series_id = ?", [SK])
    with open(os.path.join(d, 'datasets.jsonl'), 'a') as fh:
        fh.write(json.dumps({'id': 'p13', 'name': 'd-p13', 'title': 'Plati p13', 'license_title': 'OGL-ROU-1.0', 'notes': '', 'metadata_modified': '2026-01-01',
                             'organization': {'name': 'org-s', 'title': 'ORG-S'},
                             'resources': [{'id': RID13, 'name': 'Plati trimestrul 3.xlsx', 'url': 'https://data.gov.ro/dataset/p13/resource/%s/download/x.xls' % RID13, 'format': 'XLS'}]}) + '\n')


def load_tool(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), os.path.join(ROOT, 'tools', name + '.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def make_enrich(parsed, mode=None):
    """Two members of one series: the second one types `cui` as text, renames `firma` to `denumire` and has the extra column `nota`."""
    d = os.path.dirname(parsed)
    RID3, RID4 = '33333333-3333-3333-3333-333333333333', '44444444-4444-4444-4444-444444444444'
    con = duckdb.connect(os.path.join(parsed, 'catalog.duckdb'))
    for rid, pkg in ((RID3, 'p3'), (RID4, 'p4')):
        os.makedirs(os.path.join(parsed, 'tables', rid))
        con.execute("insert into resources values (?,?,?,?,?,?,?,?,?,?,?)", [rid, pkg, 'org-s', 'XLS', 'xls', 10, 'z', 'ok', None, 1, '2026-12-07T10:00:00+00:00'])
        con.execute("insert into tables values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [rid + '/0/0', rid, 0, 'S', 0, 0, 0, 2, 3, 0.9, [], [], '', 'tables/%s/0-0.parquet' % rid])
    con.execute("copy (select * from (values ('Alfa', 100, 1.5, false), ('Beta', 200, 2.5, true)) v(firma, cui, valoare, _total)) to '%s' (format parquet)" % os.path.join(parsed, 'tables', RID3, '0-0.parquet'))
    con.execute("copy (select * from (values ('Gama', '300', 3.5, 'x'), ('Delta', '400', 4.5, 'y')) v(denumire, cui, valoare, nota)) to '%s' (format parquet)" % os.path.join(parsed, 'tables', RID4, '0-0.parquet'))
    for rid, cols in ((RID3, [('Firma', 'firma', 'VARCHAR'), ('CUI', 'cui', 'BIGINT'), ('Valoare', 'valoare', 'DOUBLE')]),
                      (RID4, [('Denumire', 'denumire', 'VARCHAR'), ('CUI', 'cui', 'VARCHAR'), ('Valoare', 'valoare', 'DOUBLE'), ('Nota', 'nota', 'VARCHAR')])):
        for i, (sx, n, t) in enumerate(cols, 1):
            con.execute('insert into columns values (?,?,?,?,?,?)', [rid + '/0/0', i, sx, n, t, 0.0])
    con.close()
    with open(os.path.join(d, 'datasets.jsonl'), 'a') as fh:
        for pid, rid in (('p3', RID3), ('p4', RID4)):
            fh.write(json.dumps({'id': pid, 'name': 'serie-' + pid, 'title': 'Plati ' + pid, 'license_title': 'OGL-ROU-1.0', 'notes': '', 'metadata_modified': '2026-01-01',
                                 'organization': {'name': 'org-s', 'title': 'ORG-S'},
                                 'resources': [{'id': rid, 'name': 'f.xls', 'url': 'https://data.gov.ro/dataset/%s/resource/%s/download/f.xls' % (pid, rid), 'format': 'XLS'}]}) + '\n')
    en = duckdb.connect(os.path.join(parsed, 'enrich.duckdb'))
    en.execute('create table table_class(table_id varchar, kind varchar, tier varchar, reasons varchar[], translation_of varchar, language varchar)')
    en.execute('create table series(series_id varchar, organization varchar, org_title varchar, title varchar, signature varchar, column_names varchar[], members integer, '
               'first_period varchar, last_period varchar, view varchar, weak_members integer, dup_periods integer, cols_added integer, cols_removed integer, '
               'cols_renamed integer, drift_examples varchar[], dup_content integer, repeated integer, materialized boolean)')
    en.execute('create table series_members(series_id varchar, table_id varchar, period varchar, period_source varchar, issues varchar[], has_total boolean, duplicate_of varchar, content_hash varchar)')
    en.execute('create table series_columns(series_id varchar, canonical varchar, table_id varchar, source_name varchar, score double)')
    for tid, tier in ((TID, 'A'), (RID2 + '/0/0', 'B'), (RID3 + '/0/0', 'A'), (RID4 + '/0/0', 'A')):
        en.execute('insert into table_class values (?,?,?,?,?,?)', [tid, 'data', tier, ['x'], None, 'ro'])
    for key, dup, mat in ((SK, RID3 + '/0/0' if mode == 'dup' else None, mode == 'mat'),):
        en.execute("insert into series values (?,'org-s','ORG-S','Plati ' || ?,'denumire | cui | valoare | nota',['denumire','cui','valoare','nota'],2,'2024-01','2024-02','s_' || ?,0,0,1,0,1,['added: nota'],?,0,?)",
                   [key, key, key, 1 if dup else 0, mat])
        en.execute("insert into series_members values (?,?,'2024-01','resource_name',[],true,NULL,'h1'), (?,?,'2024-02','resource_name',[],false,?,'h2')",
                   [key, RID3 + '/0/0', key, RID4 + '/0/0', dup])
        for c, a, b in (('denumire', 'firma', 'denumire'), ('cui', 'cui', 'cui'), ('valoare', 'valoare', 'valoare'), ('nota', None, 'nota')):
            en.execute('insert into series_columns values (?,?,?,?,1.0)', [key, c, RID3 + '/0/0', a])
            en.execute('insert into series_columns values (?,?,?,?,1.0)', [key, c, RID4 + '/0/0', b])
    if mode == 'mat':     # the materialized series: one file, with one row that no member has
      os.makedirs(os.path.join(parsed, 'series'))
      en.execute("copy (select * from (values ('2024-01', 'resource_name', 'x/0/0', 'Mat', 1, 1.0, 'n', false)) v(period, period_source, table_id, denumire, cui, valoare, nota, _total)) to '%s' (format parquet)"
                 % os.path.join(parsed, 'series', 's_%s.parquet' % SK))
    if mode in ('p12b2', 'p12b3', 'p12b4'):
        add_p12b2(parsed, d, con_en=en)
    if mode in ('p12b3', 'p12b4'):
        add_p12b3(parsed, d, con_en=en)
    if mode == 'p12b4':
        add_p12b4(parsed, d, con_en=en)
    if os.path.isdir(os.path.join(parsed, 'tables', RID20)):      # the table of add_keys_catalog (P10e2) is tier A
        en.execute('insert into table_class values (?,?,?,?,?,?)', [RID20 + '/0/0', 'data', 'A', ['x'], None, 'ro'])
    en.close()
    if mode == 'p12b4':        # the value index and the register flags
        load_tool('build-value-index').main(['--parsed', parsed, '--catalog', os.path.join(d, 'datasets.jsonl'), '--workers', '1'])


@unittest.skipUnless(HAVE, 'fastapi, duckdb, mcp or httpx missing')
class SeriesApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        parsed, cat = make_fixture(cls.tmp.name)
        make_enrich(parsed)
        cls.mod = load_api()
        cls.client = TestClient(cls.mod.create_app(parsed, cat, allowed_hosts=['testserver']))
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        cls.tmp.cleanup()

    def test_tables_have_kind_tier_and_series(self):
        t = self.client.get('/v1/tables/33333333-3333-3333-3333-333333333333/0/0').json()
        self.assertEqual((t['kind'], t['tier'], t['series_id']), ('data', 'A', SK))
        self.assertEqual(t['series']['members'], 2)
        self.assertEqual(self.client.get('/v1/tables?tier=B').json()['total'], 1)
        self.assertEqual(self.client.get('/v1/tables?tier=A,B&kind=data').json()['total'], 4)
        self.assertEqual(self.client.get('/v1/tables?kind=lookup').json()['total'], 0)
        self.assertTrue(self.client.get('/v1/health').json()['enriched'])

    def test_rows_totals_param(self):
        t = '33333333-3333-3333-3333-333333333333/0/0'
        r = self.client.get('/v1/tables/%s/rows?_sort=cui' % t).json()
        self.assertEqual(r['columns'], ['firma', 'cui', 'valoare', '_total'])          # `_total` is the last column
        self.assertEqual([x[3] for x in r['rows']], [False, True])
        detail = self.client.get('/v1/tables/' + t).json()
        self.assertEqual(detail['columns'], 3)                                          # the system column is not counted
        self.assertEqual([c['name'] for c in detail['column_list']], ['firma', 'cui', 'valoare', '_total'])
        self.assertTrue(detail['column_list'][-1]['system'])
        ex = self.client.get('/v1/tables/%s/rows?_totals=exclude' % t).json()
        self.assertEqual([x[0] for x in ex['rows']], ['Alfa'])
        self.assertEqual([x[0] for x in self.client.get('/v1/tables/%s/rows?_totals=only' % t).json()['rows']], ['Beta'])
        self.assertEqual(self.client.get('/v1/tables/%s/rows?_totals=zzz' % t).status_code, 422)
        # a table without the column: exclude changes nothing, only gives no rows
        self.assertEqual(self.client.get('/v1/tables/%s/rows?_totals=exclude' % TID).json()['total'], 3)
        self.assertEqual(self.client.get('/v1/tables/%s/rows?_totals=only' % TID).json()['total'], 0)
        self.assertNotIn('_total', self.client.get('/v1/tables/%s/rows' % TID).json()['columns'])
        # the series view carries `_total`: false for a member that lacks it
        sr = self.client.get('/v1/series/' + SK + '/rows?_sort=period,denumire').json()
        self.assertEqual(sr['columns'][-1], '_total')
        self.assertEqual([x[-1] for x in sr['rows']], [False, True, False, False])
        self.assertEqual(self.client.get('/v1/series/' + SK + '/rows?_totals=exclude').json()['total'], 3)
        self.assertEqual(self.client.get('/v1/series/' + SK).json()['columns'], 4)

    def test_series_view_casts_conflicting_types(self):
        d = self.client.get('/v1/series/' + SK).json()
        types = {c['name']: c['type'] for c in d['column_list']}
        self.assertEqual(types['cui'], 'VARCHAR')            # BIGINT in one member, text in the other
        self.assertEqual(types['valoare'], 'DOUBLE')
        self.assertEqual([c['name'] for c in d['column_list']][:4], ['period', 'period_source', 'table_id', 'denumire'])
        self.assertEqual([m['period'] for m in d['members_list']], ['2024-01', '2024-02'])
        r = self.client.post('/v1/sql', json={'sql': 'select denumire, cui, nota from s_' + SK + ' order by period, denumire'}).json()
        self.assertEqual(r['rows'], [['Alfa', '100', None], ['Beta', '200', None], ['Delta', '400', 'y'], ['Gama', '300', 'x']])   # the renamed column is one column; a missing one is NULL
        self.assertEqual(r['source'][-1]['series_id'], SK)

    def test_api_series_rows_period_filter(self):
        r = self.client.get('/v1/series/' + SK + '/rows?period__gt=2024-01&_sort=denumire').json()
        self.assertEqual(r['total'], 2)
        self.assertEqual([x[r['columns'].index('denumire')] for x in r['rows']], ['Delta', 'Gama'])
        self.assertEqual(self.client.get('/v1/series/' + SK + '/rows?period__lt=2024-02').json()['total'], 2)
        self.assertEqual(self.client.get('/v1/series/' + SK + '/rows?period=2024-02&cui=300').json()['total'], 1)
        self.assertEqual(self.client.get('/v1/series/' + SK + '/rows?period__gt=2024-01&period__lt=2024-02').json()['total'], 0)
        self.assertEqual(self.client.get('/v1/series/' + SK + '/rows?nope=1').status_code, 400)
        self.assertEqual(self.client.get('/v1/series/ffffffffff/rows').status_code, 404)
        self.assertEqual(self.client.get('/v1/series/9/rows').status_code, 404)
        csvr = self.client.get('/v1/series/' + SK + '/rows?_format=csv&_sort=denumire&_columns=denumire,period')
        self.assertEqual(csvr.text.splitlines()[:2], ['denumire,period', 'Alfa,2024-01'])
        self.assertEqual(self.client.get('/v1/series/' + SK + '/columns/period/values').json()['distinct'], 2)
        found = self.client.get('/v1/series?q=plati').json()
        self.assertEqual((found['total'], found['items'][0]['view']), (1, 's_' + SK))


class _Small(unittest.TestCase):
    MODE = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        parsed, cat = make_fixture(cls.tmp.name)
        make_enrich(parsed, cls.MODE)
        cls.mod = load_api()
        cls.client = TestClient(cls.mod.create_app(parsed, cat, allowed_hosts=['testserver']))
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        cls.tmp.cleanup()


@unittest.skipUnless(HAVE, 'fastapi, duckdb, mcp or httpx missing')
class McpToolTests(_Small):
    """The five MCP tools (P12b) on the fixture: a series (two files, one with a totals row), a tier-A table and a tier-B table."""
    H = {'Accept': 'application/json, text/event-stream'}
    T3 = '33333333-3333-3333-3333-333333333333/0/0'

    def tool(self, name, **args):
        r = self.client.post('/mcp', headers=self.H, json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': name, 'arguments': args}})
        return json.loads(r.json()['result']['content'][0]['text'])

    def test_mcp_lists_five_tools(self):
        r = self.client.post('/mcp', json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}, headers=self.H)
        self.assertEqual(sorted(t['name'] for t in r.json()['result']['tools']), ['column_values', 'describe', 'find_data', 'query', 'run_sql'])
        init = self.client.post('/mcp', json={'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
            'protocolVersion': '2025-03-26', 'capabilities': {}, 'clientInfo': {'name': 't', 'version': '1'}}}, headers=self.H)
        self.assertLess(len(init.json()['result']['instructions']), 1500)

    def test_mcp_find_data_series_first(self):
        r = self.tool('find_data', query='plati')
        self.assertEqual([(c['type'], c['id']) for c in r['cards']], [('series', SK)])      # the two member tables are not listed again
        self.assertEqual((r['cards'][0]['period_from'], r['cards'][0]['period_to'], r['cards'][0]['files']), ('2024-01', '2024-02', 2))
        r = self.tool('find_data', query='firme')                                      # 'firm' also matches a column name of the series files: a title match ranks first
        self.assertEqual((r['cards'][0]['type'], r['cards'][0]['id']), ('table', TID))
        self.assertEqual(r['cards'][0]['column_names'], ['firma', 'cui', 'valoare'])
        self.assertEqual(self.tool('find_data', query='cui')['cards'][0]['type'], 'series')       # 3 letters: a whole word only; the series has the column name `cui`
        self.assertEqual([c['type'] for c in self.tool('find_data', query='', limit=10)['cards']], ['series', 'table'])     # without words: series first
        self.assertEqual(self.tool('find_data', query='plati', period='2030')['cards'], [])
        self.assertEqual(len(self.tool('find_data', query='plati', period='2024-02')['cards']), 1)

    def test_mcp_find_data_hides_tier_b(self):
        self.assertEqual(self.tool('find_data', query='judete')['cards'], [])
        r = self.tool('find_data', query='judete', include_unchecked=True)
        self.assertEqual([c['tier'] for c in r['cards']], ['B'])
        self.assertNotIn('caveats', r['cards'][0])                      # a short card (P12b3)
        self.assertEqual(self.tool('find_data', kind='nope')['code'], 'bad_argument')

    def test_mcp_query_excludes_totals(self):
        r = self.tool('query', id=self.T3, sort='firma')
        self.assertEqual([x[0] for x in r['rows']], ['Alfa'])
        self.assertNotIn('_total', r['columns'])
        self.assertEqual((r['row_count'], r['totals_rows_excluded'], r['totals']), (1, 1, 'exclude'))
        self.assertTrue(any('totals' in c for c in r['caveats']))
        r = self.tool('query', id=self.T3, totals='include', sort='firma')
        self.assertEqual([x[0] for x in r['rows']], ['Alfa', 'Beta'])
        self.assertEqual(self.tool('query', id=self.T3, totals='only')['rows'][0][0], 'Beta')
        d = self.tool('describe', id=self.T3)
        self.assertEqual([x[0] for x in d['sample_rows']], ['Alfa'])
        r = self.tool('query', id=TID, filters=[{'column': 'cui', 'op': 'ge', 'value': 200}, {'column': 'firma', 'op': 'contains', 'value': 'srl'}])
        self.assertEqual([x[0] for x in r['rows']], ['Gama SRL'])
        r = self.tool('query', id=TID, filters=[{'column': 'firma', 'op': 'in', 'value': ['Alfa SRL', 'Beta SA']}, {'column': 'cui', 'op': 'ne', 'value': 100}])
        self.assertEqual([x[0] for x in r['rows']], ['Beta SA'])
        self.assertTrue(any('column_values' in c for c in self.tool('query', id=TID, filters=[{'column': 'firma', 'op': 'eq', 'value': 'zzz'}])['caveats']))

    def test_mcp_hint_when_only_totals_rows_match(self):
        r = self.tool('query', id=self.T3, filters=[{'column': 'firma', 'op': 'eq', 'value': 'Beta'}])      # Beta is in a totals row only
        self.assertEqual((r['row_count'], r['only_totals_rows_match']), (0, 1))
        self.assertIn('totals="include"', r['caveats'][0])
        r = self.tool('query', id=self.T3, filters=[{'column': 'firma', 'op': 'eq', 'value': 'Beta'}], aggregates=[{'fn': 'count'}])
        self.assertEqual((r['rows'], r['only_totals_rows_match']), ([[0]], 1))       # an aggregate over no data row gives 0
        self.assertEqual(self.tool('query', id=self.T3, filters=[{'column': 'firma', 'op': 'eq', 'value': 'Beta'}], totals='include')['row_count'], 1)
        self.assertNotIn('only_totals_rows_match', self.tool('query', id=self.T3))
        v = self.tool('column_values', id=self.T3, column='firma')
        self.assertEqual(([x['value'] for x in v['values']], [x['value'] for x in v['values_in_totals_rows']]), (['Alfa'], ['Beta']))
        self.assertIn('totals="include"', v['totals_values_note'])
        self.assertNotIn('values_in_totals_rows', self.tool('column_values', id=TID, column='firma'))      # no totals rows in this table

    def test_mcp_query_group_by_sum(self):
        r = self.tool('query', id=SK, group_by=['period'], aggregates=[{'fn': 'sum', 'column': 'valoare'}, {'fn': 'count'}], sort='period')
        self.assertEqual(r['columns'], ['period', 'sum_valoare', 'count'])
        self.assertEqual(r['rows'], [['2024-01', 1.5, 1], ['2024-02', 8.0, 2]])        # the totals row of 2024-01 (2.5) is out
        self.assertEqual(r['row_count'], 2)
        r = self.tool('query', id=SK, aggregates=[{'fn': 'max', 'column': 'valoare'}], period_from='2024-02')
        self.assertEqual(r['rows'], [[4.5]])
        self.assertEqual(self.tool('query', id=SK, group_by=['period'], period_to='2024-01')['rows'], [['2024-01', 1]])
        self.assertEqual(self.tool('query', id=SK, group_by=['denumire'], aggregates=[{'fn': 'sum', 'column': 'valoare'}])['rows'][0][0], 'Delta')   # default sort: the first aggregate, high first
        self.assertEqual(self.tool('query', id=TID, period_from='2024')['code'], 'no_period')

    def test_mcp_query_refuses_sum_on_text(self):
        r = self.tool('query', id=SK, aggregates=[{'fn': 'sum', 'column': 'cui'}])        # `cui` is text in the series
        self.assertEqual((r['refused'], r['code']), (True, 'not_numeric'))
        self.assertIn('hint', r)
        self.assertEqual(self.tool('query', id=SK, aggregates=[{'fn': 'avg', 'column': 'denumire'}])['code'], 'not_numeric')
        self.assertEqual(self.tool('query', id=SK, aggregates=[{'fn': 'min', 'column': 'cui'}])['rows'], [['100']])        # min and max are allowed on text
        self.assertEqual(self.tool('query', id=SK, aggregates=[{'fn': 'sum', 'column': 'nope'}])['code'], 'unknown_column')
        self.assertEqual(self.tool('query', id=SK, aggregates=[{'fn': 'median', 'column': 'valoare'}])['code'], 'unknown_function')
        self.assertEqual(self.tool('query', id=SK, filters=[{'column': 'valoare', 'op': 'like', 'value': 1}])['code'], 'unknown_op')
        self.assertEqual(self.tool('query', id=TID, filters=[{'column': 'cui', 'op': 'eq', 'value': 'abc'}])['code'], 'bad_value')
        self.assertEqual(self.tool('query', id='ffffffffff')['code'], 'unknown_id')
        self.assertEqual(self.tool('describe', id='nope')['code'], 'unknown_id')
        self.assertEqual(self.tool('query', id=SK, group_by=['period'], aggregates=[{'fn': 'count'}], sort='valoare')['code'], 'unknown_column')
        self.assertIn('describe', self.tool('column_values', id=TID, column='firm')['hint'])

    def test_mcp_describe_series_periods(self):
        d = self.tool('describe', id=SK)
        self.assertEqual((d['type'], d['kind'], d['tier'], d['files']), ('series', 'data', 'A', 2))
        self.assertEqual((d['periods']['first'], d['periods']['last'], d['periods']['count'], d['periods']['gaps']), ('2024-01', '2024-02', 2, []))
        self.assertEqual(d['duplicate_periods'], [])
        cols = {c['name']: c for c in d['columns']}
        self.assertEqual(cols['cui']['type'], 'VARCHAR')
        self.assertEqual(cols['nota']['empty_share'], 0.333)       # 1 of 3 data rows lacks it (the totals row is not counted)
        self.assertEqual(cols['denumire']['source_header'], 'firma')
        self.assertEqual(len(d['sample_rows']), 3)
        self.assertEqual(d['sql_view'], 's_' + SK)
        self.assertTrue(any('coloanele s-au schimbat' in c for c in d['caveats']))
        t = self.tool('describe', id=TID)
        self.assertEqual([c['name'] for c in t['columns']], ['firma', 'cui', 'valoare'])
        self.assertEqual(t['columns'][0]['source_header'], 'Firma')
        self.assertEqual(t['columns'][2]['examples'], [5.5, 6.5])
        self.assertEqual(self.tool('column_values', id=TID, column='firma')['distinct'], 3)
        self.assertEqual(self.tool('column_values', id=SK, column='period')['values'], [{'value': '2024-02', 'count': 2}, {'value': '2024-01', 'count': 1}])

    def test_mcp_answer_has_citation(self):
        r = self.tool('query', id=TID)
        self.assertEqual(r['citation'], 'Sursa: data.gov.ro, ORG-A, „Lista firme”, https://data.gov.ro/dataset/p1/resource/%s/download/f.csv. Licență: OGL-ROU-1.0.' % RID)
        self.assertEqual(r['source']['licence'], 'OGL-ROU-1.0')
        self.assertTrue(self.tool('query', id=TID, lang='en')['citation'].startswith('Source: data.gov.ro, ORG-A, "Lista firme", https://'))
        self.assertTrue(self.tool('query', id=TID, lang='en')['citation'].endswith('Licence: OGL-ROU-1.0.'))
        r = self.tool('query', id=SK, group_by=['period'])
        self.assertIn('seria „Plati %s” din 2 seturi de date (primele 2:' % SK, r['citation'])
        self.assertEqual((r['source']['datasets'], len(r['source']['dataset_list'])), (2, 2))
        r = self.tool('query', id=SK, period_to='2024-01', group_by=['period'])
        self.assertEqual(r['source']['datasets'], 1)               # only the files in the period range
        for name, args in (('describe', {'id': SK}), ('column_values', {'id': TID, 'column': 'firma'}), ('run_sql', {'sql': 'select * from %s' % VIEW})):
            self.assertIn('Sursa: data.gov.ro', self.tool(name, **args)['citation'], name)
        self.assertIn('where not _total', self.tool('run_sql', sql='select 1')['totals_rows'])

    def test_mcp_answer_size_cap(self):
        r = self.tool('run_sql', sql="select repeat('x', 150) as c, i from range(1000) t(i)")
        self.assertTrue(r['truncated'])
        self.assertLessEqual(len(json.dumps(r, ensure_ascii=False)), 20 * 1024)
        self.assertGreater(len(r['rows']), 10)
        big = self.mod.fit({'rows': [['x' * 100] for _ in range(1000)], 'cards': [{'a': 'y' * 500}] * 100}, 20 * 1024)
        self.assertLessEqual(len(json.dumps(big)), 20 * 1024)
        self.assertEqual(self.tool('run_sql', sql='drop view x')['code'], 'sql_error')


@unittest.skipUnless(HAVE, 'fastapi, duckdb, mcp or httpx missing')
class McpFixesTests(_Small):
    """P12b2: same-title cards, one file for each period, context and file-name search, match signal, units, hints in the answer language."""
    MODE = 'p12b2'
    H = McpToolTests.H
    tool = McpToolTests.tool
    T3 = McpToolTests.T3

    def test_mcp_same_title_cards_have_subtitles(self):
        cards = self.tool('find_data', query='raport lunar')['cards']
        self.assertEqual(len(cards), 2)
        subs = [c['subtitle'] for c in cards]
        self.assertEqual(len(set(subs)), 2)                              # the subtitles differ
        self.assertTrue(any('Iulie' in x or 'August' in x for x in subs))
        self.assertTrue(any('PATURI IN SPITALE' in x for x in subs))      # the file name that the other card lacks

    def test_mcp_query_one_file_per_period(self):
        d = self.tool('describe', id=SK)
        g = d['duplicate_period_groups']
        self.assertEqual((g['overlap'], g['files_left_out_by_default']), (1, 1))
        r = self.tool('query', id=SK, aggregates=[{'fn': 'count'}])
        self.assertEqual((r['rows'], r['members'], r['files_left_out']), ([[4]], 'default', 1))       # the file of 2024-01 that is not the newest is out
        self.assertTrue(any('members="all"' in c for c in r['caveats']))
        r = self.tool('query', id=SK, aggregates=[{'fn': 'count'}], members='all')
        self.assertEqual((r['rows'], r['files_left_out']), ([[5]], 0))
        r = self.tool('query', id=SK, aggregates=[{'fn': 'count'}], period_from='2024-02')
        self.assertEqual((r['rows'], r['files_left_out']), ([[2]], 0))                              # the range does not reach 2024-01
        self.assertEqual(self.tool('query', id=SK, members='some')['code'], 'bad_argument')

    def test_mcp_find_data_matches_file_name(self):
        r = self.tool('find_data', query='paturi spitale')
        self.assertEqual([c['title'] for c in r['cards']], ['Raport lunar'])
        self.assertIn('PATURI IN SPITALE', self.tool('describe', id=r['cards'][0]['id'])['context'])      # the card has no context; describe has it

    def test_mcp_find_data_no_match_signal(self):
        self.assertEqual(self.tool('find_data', query='firme')['match'], 'good')
        r = self.tool('find_data', query='zzzzqq')
        self.assertEqual((r['match'], r['cards']), ('none', []))
        self.assertIn('data.gov.ro', r['match_note'])
        self.assertIn('may not be', self.tool('find_data', query='zzzzqq', lang='en')['match_note'])
        w = self.tool('find_data', query='firme zzzzqq')                 # one of two content words: a weak match
        self.assertEqual((w['match'], w['words_found'], w['words_missing']), ('weak', ['firme'], ['zzzzqq']))
        self.assertEqual(self.tool('find_data', query='spitale')['match'], 'good')       # the file name is in the context

    def test_mcp_same_title_cards_differ(self):
        cards = self.tool('find_data', query='raport lunar')['cards']
        d = [c['differs'] for c in cards]
        self.assertEqual(len(set(d)), 2)
        self.assertTrue(any('file: PATURI IN SPITALE' in x for x in d))
        self.assertTrue(any('columns: paturi' in x for x in d))        # the first column names that the other card lacks
        self.assertNotIn('differs', self.tool('find_data', query='plati')['cards'][0])      # one title: nothing to tell apart

    def test_mcp_describe_unit_and_context(self):
        cols = {c['name']: c for c in self.tool('describe', id=RID7 + '/0/0')['columns']}
        self.assertEqual((cols['suma']['unit'], cols['suma']['unit_source']), ('lei', 'title rows'))      # the title rows say "lei"
        cols = {c['name']: c for c in self.tool('describe', id=RID8 + '/0/0')['columns']}
        self.assertEqual((cols['suma']['unit'], cols['suma']['unit_source']), ('%', 'header'))
        self.assertIsNone(cols['paturi']['unit'])
        self.assertIn('unitatea nu este dată', cols['paturi']['unit_note'])
        self.assertIn('no unit', [c for c in self.tool('describe', id=RID8 + '/0/0', lang='en')['columns'] if c['name'] == 'paturi'][0]['unit_note'])
        self.assertIn('Valori in lei', self.tool('describe', id=RID7 + '/0/0')['context'])

    def test_mcp_query_warns_about_mixed_currencies(self):
        r = self.tool('query', id=RID7 + '/0/0', aggregates=[{'fn': 'sum', 'column': 'suma'}])
        self.assertEqual(r['rows'], [[11]])
        self.assertTrue(any('moneda' in c for c in r['caveats']))
        r = self.tool('query', id=RID7 + '/0/0', filters=[{'column': 'moneda', 'op': 'eq', 'value': 'RON'}], aggregates=[{'fn': 'sum', 'column': 'suma'}])
        self.assertFalse(any('moneda' in c for c in r['caveats']))

    def test_mcp_refusal_hint_follows_lang(self):
        self.assertIn('apelează', self.tool('query', id=SK, aggregates=[{'fn': 'sum', 'column': 'cui'}])['hint'])
        self.assertIn('call column_values', self.tool('query', id=SK, aggregates=[{'fn': 'sum', 'column': 'cui'}], lang='en')['hint'])
        self.assertIn('find_data', self.tool('describe', id='nope', lang='en')['hint'])


@unittest.skipUnless(HAVE, 'fastapi, duckdb, mcp or httpx missing')
class McpRound3Tests(_Small):
    """P12b3: match by content words, organization acronyms, one file of a series, short answers, rate limit."""
    MODE = 'p12b3'
    H = McpToolTests.H
    tool = McpToolTests.tool

    def test_mcp_match_needs_most_content_words(self):
        r = self.tool('find_data', query='lista de firme din')              # `de` and `din` are not content words
        self.assertEqual((r['match'], r['words_found'], r['words_missing']), ('good', ['lista', 'firme'], []))
        r = self.tool('find_data', query='firme salariul mediu')           # 1 of 3 words
        self.assertEqual((r['match'], r['words_found'], r['words_missing']), ('weak', ['firme'], ['salariul', 'mediu']))
        self.assertEqual((r['cards'][0]['title'], r['cards'][0]['match']), ('Lista firme', 'weak'))
        r = self.tool('find_data', query='lista firme zzzzqq')             # 2 of 3 words: 67%
        self.assertEqual(r['match'], 'good')
        for q in ('rata inflatiei 2025', 'salariul mediu net judete'):
            r = self.tool('find_data', query=q)
            self.assertNotEqual(r['match'], 'good', q)
            self.assertTrue(r['words_missing'], q)
            self.assertIn('match_note', r)
        self.assertEqual(self.tool('find_data', query='judete', include_unchecked=True)['match'], 'good')     # a column-name match alone is not enough, a title match is
        r = self.tool('find_data', query='cui')                            # the word is a column name of the series only; since P12b4 a column name counts
        self.assertEqual((r['match'], r['words_found']), ('good', ['cui']))

    def test_mcp_organization_acronym(self):
        self.assertEqual(self.mod.org_aliases(ANPIS), ['anpis'])
        self.assertEqual(self.mod.org_aliases('Autoritatea pentru Digitalizarea României'), ['adr'])
        self.assertEqual(self.mod.org_aliases('Agenția Română'), [])      # 2 initials only
        self.assertEqual(self.mod.org_aliases('Autoritatea pentru Digitalizarea României (ADR)'), ['adr'])
        self.assertEqual(self.mod.org_aliases('Inspectoratul de Stat în Construcții'), ['isc'])
        for kw in ({'organization': 'ANPIS'}, {'organization': 'anpis', 'query': 'venit'}, {'query': 'ANPIS'}):
            r = self.tool('find_data', **kw)
            self.assertEqual([c['title'] for c in r['cards']], ['Venit minim de incluziune'], kw)
        self.assertEqual(self.tool('find_data', organization='ANPXX')['cards'], [])
        self.assertEqual(self.tool('find_data', query='venit', organization='ORG-S')['cards'], [])

    def test_mcp_series_matching_files(self):
        r = self.tool('find_data', query='plati martie')
        card = [c for c in r['cards'] if c['id'] == SK][0]
        self.assertEqual(card['matching_files'][0], {'table_id': RID10 + '/0/0', 'period': '2024-03', 'file': 'Plati martie.xlsx'})
        self.assertLessEqual(len(card['matching_files']), 3)
        r = self.tool('find_data', query='plati')                           # every file has the word, none stands out more than the others: the 3 newest of the best
        self.assertLessEqual(len([c for c in r['cards'] if c['id'] == SK][0].get('matching_files', [])), 3)
        q = self.tool('query', id=SK, file=RID10 + '/0/0', sort='denumire', totals='include')
        self.assertEqual([x[q['columns'].index('denumire')] for x in q['rows']], ['Alfa', 'Beta'])
        self.assertEqual((q['row_count'], q['source']['files']), (2, 1))
        self.assertEqual(self.tool('query', id=SK, file=RID10 + '/0/0', aggregates=[{'fn': 'count'}])['rows'], [[1]])        # the totals row is out
        self.assertEqual(self.tool('query', id=SK, file='nope/0/0')['code'], 'unknown_file')
        self.assertEqual(self.tool('query', id=TID, file=RID10 + '/0/0')['code'], 'bad_argument')

    def test_mcp_short_answers(self):
        r = self.tool('find_data', query='plati')
        keys = {'id', 'type', 'title', 'subtitle', 'organization', 'period_from', 'period_to', 'files', 'rows', 'match', 'tier', 'matching_files', 'column_names', 'register', 'differs'}
        for c in r['cards']:
            self.assertLessEqual(set(c), keys)
            self.assertLessEqual(len(c['column_names']), 5)
            self.assertLessEqual(len(json.dumps(c, ensure_ascii=False)), 1500)
        full = self.tool('describe', id=SK)
        short = self.tool('describe', id=SK, detail='columns')
        self.assertEqual([c['name'] for c in short['columns']], [c['name'] for c in full['columns']])
        self.assertEqual(set(short['columns'][0]), {'name', 'type', 'unit'})
        self.assertLess(len(json.dumps(short)), len(json.dumps(full)))
        self.assertNotIn('sample_rows', short)
        self.assertIn('citation', short)
        t = self.tool('describe', id=TID, detail='columns')
        self.assertEqual([(c['name'], c['type']) for c in t['columns']], [('firma', 'VARCHAR'), ('cui', 'BIGINT'), ('valoare', 'DOUBLE')])
        self.assertEqual(self.tool('describe', id=TID, detail='x')['code'], 'bad_argument')

    def test_mcp_rate_limit_says_how_long_to_wait(self):
        api = self.client.app.state.api
        old = api.rate_limit
        api.rate_limit = 3
        api.mcp_limiter.clear()
        try:
            for _ in range(3):
                self.assertNotIn('refused', self.tool('find_data', query='firme'))
            r = self.tool('find_data', query='firme', lang='en')
            self.assertEqual((r['refused'], r['code']), (True, 'rate_limit'))
            self.assertTrue(1 <= r['retry_after_seconds'] <= 60)
            self.assertIn('%d seconds' % r['retry_after_seconds'], r['hint'])
            self.assertIn('3 calls per minute', r['reason'])
        finally:
            api.rate_limit = old
            api.mcp_limiter.clear()


@unittest.skipUnless(HAVE, 'fastapi, duckdb, mcp or httpx missing')
class SeriesDuplicateTests(_Small):
    MODE = 'dup'

    def test_view_leaves_out_a_duplicate_member(self):
        r = self.client.get('/v1/series/' + SK + '/rows?_sort=denumire').json()
        self.assertEqual(r['total'], 2)                      # the second member is a duplicate of the first
        d = self.client.get('/v1/series/' + SK).json()
        self.assertEqual(d['duplicate_content_members'], 1)
        self.assertEqual([m['duplicate_of'] for m in d['members_list']], [None, '33333333-3333-3333-3333-333333333333/0/0'])


@unittest.skipUnless(HAVE, 'fastapi, duckdb, mcp or httpx missing')
class SeriesMaterializedTests(_Small):
    MODE = 'mat'

    def test_view_reads_the_materialized_file(self):
        r = self.client.get('/v1/series/' + SK + '/rows').json()
        self.assertEqual((r['total'], r['rows'][0][r['columns'].index('denumire')]), (1, 'Mat'))      # the file, not the members
        self.assertEqual(self.client.post('/v1/sql', json={'sql': 'select count(*) from s_' + SK}).json()['rows'], [[1]])


def load_bundle_tool():
    spec = importlib.util.spec_from_file_location('build_bundle', os.path.join(ROOT, 'tools', 'build-bundle.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


VIEW2 = 't_22222222_2222_2222_2222_222222222222_s0_t0'
HJ = {'Accept': 'application/json, text/event-stream'}


@unittest.skipUnless(HAVE, 'fastapi, duckdb, mcp or httpx missing')
class DeployTests(unittest.TestCase):
    """P12c1: the bundle, views on first use, rate limits, host names."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.parsed, self.cat = make_fixture(self.tmp.name)
        self.mod = load_api()

    def tearDown(self):
        self.tmp.cleanup()

    def app(self, **kw):
        return self.mod.create_app(self.parsed, self.cat, allowed_hosts=['testserver'], **kw)

    def mcp(self, client, name='find_data', **args):
        r = client.post('/mcp', headers=HJ, json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': name, 'arguments': args}})
        return json.loads(r.json()['result']['content'][0]['text'])

    def test_bundle_keeps_tier_a_and_series_members(self):
        make_enrich(self.parsed)                          # tier A: TID, RID3, RID4; tier B: RID2 (no series)
        en = duckdb.connect(os.path.join(self.parsed, 'enrich.duckdb'))
        en.execute("update table_class set tier = 'B' where table_id like '44444444%'")      # a tier-B member of the series stays
        en.close()
        out = os.path.join(self.tmp.name, 'bundle')
        info = load_bundle_tool().build(self.parsed, out)
        self.assertEqual((info['tables'], info['series']), (3, 1))
        cat = duckdb.connect(os.path.join(out, 'catalog.duckdb'), read_only=True)
        self.assertEqual(sorted(r[0] for r in cat.execute('select table_id from tables').fetchall()),
                         sorted([TID, '33333333-3333-3333-3333-333333333333/0/0', '44444444-4444-4444-4444-444444444444/0/0']))
        self.assertEqual({r[0] for r in cat.execute('select distinct table_id from columns').fetchall()}, {r[0] for r in cat.execute('select table_id from tables').fetchall()})
        self.assertEqual(cat.execute('select count(*) from resources').fetchone()[0], 3)
        self.assertNotIn('datapusher', [r[0] for r in cat.execute('select table_name from duckdb_tables()').fetchall()])
        cat.close()
        en = duckdb.connect(os.path.join(out, 'enrich.duckdb'), read_only=True)
        self.assertEqual([en.execute('select count(*) from %s' % t).fetchone()[0] for t in ('table_class', 'series', 'series_members', 'series_columns')], [3, 1, 2, 8])
        en.close()
        self.assertTrue(os.path.isfile(os.path.join(out, 'tables', RID, '0-0.parquet')))
        self.assertFalse(os.path.exists(os.path.join(out, 'tables', RID2)))
        with open(os.path.join(out, 'bundle.json')) as fh:
            self.assertEqual(json.load(fh)['tables'], 3)
        with self.assertRaises(SystemExit):               # the output folder exists: no overwrite
            load_bundle_tool().build(self.parsed, out)
        client = TestClient(self.mod.create_app(out, self.cat, allowed_hosts=['testserver']))      # the API serves the bundle
        self.assertEqual(client.get('/v1/tables/%s/rows' % TID).status_code, 200)
        self.assertEqual(client.get('/v1/tables/%s/0/0/rows' % RID2).status_code, 404)

    def test_view_made_on_first_use(self):
        c = TestClient(self.app())
        api = c.app.state.api
        self.assertNotIn(VIEW2, api.made)
        self.assertLessEqual(len(api.made), 1)            # startup makes at most the view of the first table (the lock check)
        self.assertEqual(c.get('/v1/tables/%s/0/0/rows' % RID2).status_code, 200)
        self.assertIn(VIEW2, api.made)
        self.assertEqual(c.get('/v1/health').json()['views'], 2)

    def test_sql_view_on_first_use(self):
        c = TestClient(self.app())
        api = c.app.state.api
        self.assertNotIn(VIEW2, api.made)
        r = c.post('/v1/sql', json={'sql': 'select count(*) from %s' % VIEW2})
        self.assertEqual((r.status_code, r.json()['rows']), (200, [[2]]))
        self.assertIn(VIEW2, api.made)

    def test_sql_unknown_view_is_404(self):
        c = TestClient(self.app())
        api = c.app.state.api
        self.assertEqual(c.get('/v1/tables/99999999-9999-9999-9999-999999999999/0/0/rows').status_code, 404)
        r = c.post('/v1/sql', json={'sql': 'select * from t_99999999_9999_9999_9999_999999999999_s0_t0'})
        self.assertEqual(r.status_code, 400)              # the same refusal as before: the view does not exist
        self.assertIn('does not exist', r.json()['error'])
        self.assertNotIn('t_99999999_9999_9999_9999_999999999999_s0_t0', api.made)

    def test_rate_limit_per_client(self):
        app = self.app(rate_limit=3)
        a = TestClient(app, client=('10.0.0.1', 1))
        b = TestClient(app, client=('10.0.0.2', 1))
        a.__enter__()
        try:
            url = '/v1/tables/%s/rows' % TID
            self.assertEqual([a.get(url).status_code for _ in range(4)], [200, 200, 200, 429])
            r = a.get(url)
            self.assertTrue(1 <= int(r.headers['Retry-After']) <= 60)
            self.assertEqual(b.get(url).status_code, 200)                       # another client has its own window
            self.assertEqual(a.post('/v1/sql', json={'sql': 'select 1'}).status_code, 429)
            for _ in range(3):                                                  # MCP: the window of a client, by peer address
                self.assertNotIn('refused', self.mcp(b, query='firme'))
            r = self.mcp(b, query='firme')
            self.assertEqual((r['refused'], r['code']), (True, 'rate_limit'))
            self.assertNotIn('refused', self.mcp(TestClient(app, client=('10.0.0.3', 1)), query='firme'))
        finally:
            a.__exit__(None, None, None)

    def test_rate_limit_global(self):
        app = self.app(rate_limit=3, global_rate_limit=4)
        a = TestClient(app, client=('10.0.0.1', 1))
        b = TestClient(app, client=('10.0.0.2', 1))
        a.__enter__()
        try:
            for _ in range(3):
                self.assertNotIn('refused', self.mcp(a, query='firme'))
            self.assertNotIn('refused', self.mcp(b, query='firme'))             # the fourth call of all
            r = self.mcp(b, query='firme', lang='en')
            self.assertEqual((r['refused'], r['code']), (True, 'rate_limit'))
            self.assertIn('4 calls per minute for all clients', r['reason'])
        finally:
            a.__exit__(None, None, None)

    def test_sql_one_at_a_time(self):
        c = TestClient(self.app())
        api = c.app.state.api
        api.sql_wait = 0.2
        self.assertTrue(api.sql_gate.acquire(timeout=1))                         # a statement is running
        try:
            r = c.post('/v1/sql', json={'sql': 'select 1'})
            self.assertEqual(r.status_code, 429)
            self.assertIn('Retry-After', r.headers)
        finally:
            api.sql_gate.release()
        self.assertEqual(c.post('/v1/sql', json={'sql': 'select 1'}).status_code, 200)

    def test_allowed_host_option(self):
        app = self.mod.create_app(self.parsed, self.cat, allowed_hosts=['data.example.org'])
        init = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}
        with TestClient(app, base_url='http://data.example.org') as c:
            self.assertEqual(c.post('/mcp', headers=dict(HJ, Origin='https://data.example.org'), json=init).status_code, 200)
            self.assertEqual(c.post('/mcp', headers=dict(HJ, Origin='https://evil.example.com'), json=init).status_code, 403)
            self.assertEqual(c.post('/mcp', headers=dict(HJ, Host='other.example.org'), json=init).status_code, 421)
        calls = []
        import uvicorn
        keep = uvicorn.run
        uvicorn.run = lambda app, **kw: calls.append(kw)
        try:
            self.mod.main(['--parsed', self.parsed, '--catalog', self.cat, '--allowed-host', 'a.example.org', '--allowed-host', 'b.example.org',
                           '--proxy-headers', '--host', '0.0.0.0', '--port', '8099', '--memory-limit', '512MB'])
            self.mod.main(['--parsed', self.parsed, '--catalog', self.cat])
        finally:
            uvicorn.run = keep
        self.assertEqual((calls[0]['host'], calls[0]['port'], calls[0]['proxy_headers'], calls[0]['forwarded_allow_ips']), ('0.0.0.0', 8099, True, '127.0.0.1'))
        self.assertEqual((calls[1]['host'], 'proxy_headers' in calls[1]), ('127.0.0.1', False))


if __name__ == '__main__':
    unittest.main()


@unittest.skipUnless(HAVE, 'fastapi, duckdb, mcp or httpx missing')
class McpRound4Tests(_Small):
    """P12b4: cell values and word weights in the search, coverage, folded text filters, registers, month and quarter, count_distinct and having."""
    MODE = 'p12b4'
    H = McpToolTests.H
    tool = McpToolTests.tool

    def test_value_index_has_small_text_columns_only(self):
        con = duckdb.connect(os.path.join(os.path.dirname(self.client.app.state.api.tables_dir), 'valhay.duckdb'), read_only=True)
        v = dict(con.execute('select table_id, vals from vals').fetchall())
        self.assertEqual(v[RID7 + '/0/0'], ['cluj', 'eur', 'iasi', 'ron'])        # folded; a number column is not in
        self.assertEqual(v[TID], ['alfa srl', 'beta sa', 'gama srl'])

    def test_mcp_find_data_searches_cell_values(self):
        r = self.tool('find_data', query='ron', include_unchecked=True)
        self.assertEqual(r['cards'][0]['id'], RID7 + '/0/0')                       # `ron` is a cell value of the table only
        self.assertEqual((r['match'], r['coverage']), ('good', 'found'))

    def test_mcp_rare_word_weighs_more(self):
        api = self.client.app.state.api
        w = api.word_weights(self.mod.query_words('plati ron'))
        self.assertEqual(len(w), 2)
        self.assertGreater(w[1], w[0])        # `ron` is in one card (a cell value), `plati` in more

    def test_mcp_year_keeps_full_weight(self):
        api = self.client.app.state.api
        year, number = api.word_weights(self.mod.query_words('2025 500'))
        self.assertEqual((year, number), (1.0, 0.25))          # a word that no card has weighs 1.0; a year keeps it, another number weighs a quarter

    def test_mcp_catalog_memory_limit(self):
        api = self.client.app.state.api
        self.assertEqual(api.main.execute("select current_setting('memory_limit')").fetchone()[0].replace(' ', '').upper()[:3], '488')       # 512MB reads as 488.2 MiB

    def test_mcp_coverage_absent(self):
        r = self.tool('find_data', query='plati bitcoin')
        self.assertEqual(r['coverage'], 'absent')
        self.assertIn('bitcoin', r['coverage_note'])
        self.assertEqual(self.tool('find_data', query='plati')['coverage'], 'found')
        self.assertEqual(self.tool('find_data', query='zzzzqq')['coverage'], 'absent')

    def test_mcp_text_filter_is_folded(self):
        for op, v in (('eq', 'CLUJ'), ('eq', ' cluj '), ('in', ['CLUJ', 'x']), ('contains', 'LUJ')):
            r = self.tool('query', id=RID7 + '/0/0', filters=[{'column': 'judet', 'op': op, 'value': v}])
            self.assertEqual(r['row_count'], 1, (op, v))
            self.assertEqual(r['filters_applied'][0]['matched_values'], ['Cluj'])      # the raw value
        r = self.tool('query', id=RID2 + '/0/0', filters=[{'column': 'judet', 'op': 'eq', 'value': 'Iași'}])      # an accent in the filter, none in the data
        self.assertEqual((r['row_count'], r['filters_applied'][0]['matched_values']), (1, ['Iasi']))
        self.assertEqual(self.mod.fold(' Ţară Şi Ș '), 'tara si s')
        r = self.tool('query', id=RID7 + '/0/0', filters=[{'column': 'judet', 'op': 'ne', 'value': 'cluj'}])
        self.assertEqual(r['row_count'], 1)

    def test_mcp_register_uses_newest_file(self):
        api = self.client.app.state.api
        self.assertIn(SK, api.registers)
        card = [c for c in self.tool('find_data', query='plati')['cards'] if c['id'] == SK][0]
        self.assertTrue(card['register'])
        d = self.tool('describe', id=SK, lang='en')
        self.assertTrue(d['register'])
        self.assertIn('register', d['register_note'])
        r = self.tool('query', id=SK, aggregates=[{'fn': 'count'}])
        self.assertEqual(r['rows'], [[1]])              # the newest file (2024-Q3) has one data row
        self.assertTrue(r['register'])
        self.assertIn('2024-Q3', r['caveats'][0])
        self.assertEqual(r['source']['files'], 1)
        r = self.tool('query', id=SK, aggregates=[{'fn': 'count'}], members='all')
        self.assertGreater(r['rows'][0][0], 1)
        self.assertNotIn('register', r)
        r = self.tool('query', id=SK, aggregates=[{'fn': 'count'}], period_from='2024-03', period_to='2024-04')
        self.assertEqual(r['rows'], [[2]])             # a period reads the files of that period
        v = self.tool('column_values', id=SK, column='denumire')
        self.assertEqual([x['value'] for x in v['values']], ['Zeta'])
        self.assertTrue(v['register'])

    def test_mcp_month_matches_quarter(self):
        pm = self.mod.period_months
        self.assertEqual(pm('2024-Q3'), (2024 * 12 + 6, 2024 * 12 + 8))
        self.assertEqual(pm('2024-S1'), (2024 * 12, 2024 * 12 + 5))
        self.assertIsNone(pm('abc'))
        pin = self.mod.period_in
        self.assertTrue(pin('2024-Q3', '2024-08', '2024-08'))
        self.assertTrue(pin('2024', '2024-08', '2024-08'))
        self.assertFalse(pin('2024-Q2', '2024-08', '2024-08'))
        self.assertTrue(pin('2024-03-15', '2024-03', '2024-03'))
        r = self.tool('query', id=SK, aggregates=[{'fn': 'count'}], period_from='2024-08', period_to='2024-08')
        self.assertEqual(r['rows'], [[1]])
        self.assertEqual(r['source']['files'], 1)
        self.assertEqual(self.tool('query', id=SK, aggregates=[{'fn': 'count'}], period_from='2024-10')['rows'], [[0]])
        self.assertEqual(len(self.tool('find_data', query='plati', period='2024-08')['cards']), 1)       # find_data too: the series ends in 2024-Q3
        self.assertEqual(self.tool('find_data', query='plati', period='2024-11')['cards'], [])

    def test_mcp_count_distinct(self):
        r = self.tool('query', id=RID7 + '/0/0', aggregates=[{'fn': 'count_distinct', 'column': 'judet'}, {'fn': 'count'}])
        self.assertEqual((r['columns'], r['rows']), (['count_distinct_judet', 'count'], [[2, 2]]))
        r = self.tool('query', id=SK, members='all', aggregates=[{'fn': 'count_distinct', 'column': 'denumire'}], totals='include')
        self.assertEqual(r['rows'], [[6]])           # Alfa, Beta, Eps, Gama, Delta, Zeta
        self.assertEqual(self.tool('query', id=SK, aggregates=[{'fn': 'count_distinct'}])['code'], 'bad_argument')

    def test_mcp_having(self):
        r = self.tool('query', id=SK, members='all', group_by=['denumire'], aggregates=[{'fn': 'count'}], having=[{'column': 'count', 'op': 'ge', 'value': 2}])
        self.assertEqual(sorted(x[0] for x in r['rows']), ['Alfa'])
        self.assertEqual(r['row_count'], 1)
        self.assertTrue(r['filters_applied'][-1]['having'])
        r = self.tool('query', id=SK, members='all', group_by=['denumire'], aggregates=[{'fn': 'count'}], having=[{'column': 'count', 'op': 'lt', 'value': 2}])
        self.assertEqual(sorted(x[0] for x in r['rows']), ['Delta', 'Eps', 'Gama', 'Zeta'])
        self.assertEqual(self.tool('query', id=SK, having=[{'column': 'count', 'op': 'gt', 'value': 1}])['code'], 'bad_argument')
        self.assertEqual(self.tool('query', id=SK, group_by=['denumire'], having=[{'column': 'nope', 'op': 'gt', 'value': 1}])['code'], 'unknown_column')


RID20 = '20202020-2020-2020-2020-202020202020'


def add_keys_catalog(parsed, d):
    """P10e2 fixture, part 1 (before make_enrich): a table that writes CLUJ, with a DOUBLE SIRUTA column."""
    con = duckdb.connect(os.path.join(parsed, 'catalog.duckdb'))
    os.makedirs(os.path.join(parsed, 'tables', RID20))
    con.execute("insert into resources values (?,?,?,?,?,?,?,?,?,?,?)", [RID20, 'p20', 'org-k', 'CSV', 'text', 10, 'k', 'ok', None, 1, '2026-12-07T10:00:00+00:00'])
    con.execute("insert into tables values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [RID20 + '/0/0', RID20, 0, 'S', 0, 0, 0, 2, 3, 0.9, [], [], '', 'tables/%s/0-0.parquet' % RID20])
    con.execute("copy (select * from (values ('CLUJ', 7, 54975.0), ('BIHOR', 8, 12.0)) v(judet, n, siruta)) to '%s' (format parquet)" % os.path.join(parsed, 'tables', RID20, '0-0.parquet'))
    for i, (sx, n, t) in enumerate((('Judet', 'judet', 'VARCHAR'), ('N', 'n', 'BIGINT'), ('Siruta', 'siruta', 'DOUBLE')), 1):
        con.execute('insert into columns values (?,?,?,?,?,?)', [RID20 + '/0/0', i, sx, n, t, 0.0])
    con.close()
    with open(os.path.join(d, 'datasets.jsonl'), 'a') as fh:
        fh.write(json.dumps({'id': 'p20', 'name': 'd-p20', 'title': 'Lista pe judete', 'license_title': 'OGL-ROU-1.0', 'notes': '', 'metadata_modified': '2026-01-01',
                             'organization': {'name': 'org-k', 'title': 'ORG-K'},
                             'resources': [{'id': RID20, 'name': 'k.csv', 'url': 'https://data.gov.ro/dataset/p20/resource/%s/download/k.csv' % RID20, 'format': 'CSV'}]}) + '\n')


def add_keys(parsed, d):
    """P10e2 fixture, part 2 (after make_enrich): keys.duckdb. The key columns of the series are faked: `firma` of RID3 and `denumire` of RID4 are county columns (other source names, one canonical name)."""
    R3, R4, R7 = '33333333-3333-3333-3333-333333333333/0/0', '44444444-4444-4444-4444-444444444444/0/0', RID7 + '/0/0'
    ky = duckdb.connect(os.path.join(parsed, 'keys.duckdb'))
    ky.execute('create table key_columns(table_id varchar, "column" varchar, key varchar, method varchar, resolved_share double, distinct_values bigint)')
    ky.execute('create table key_values(table_id varchar, "column" varchar, raw varchar, key varchar, value varchar)')
    ky.execute('create table cui_names(cui bigint, institutie_id varchar, name varchar, county varchar)')
    ky.execute('create table refs(source varchar, path varchar, sha1 varchar, rows bigint, read_at varchar)')
    for t, c, k, sh in ((RID2 + '/0/0', 'judet', 'county', 1.0), (RID20 + '/0/0', 'judet', 'county', 1.0), (RID20 + '/0/0', 'siruta', 'siruta', 1.0), (R7, 'judet', 'county', 1.0), (R7, 'moneda', 'county', 0.5),
                        (R3, 'firma', 'county', 1.0), (R4, 'denumire', 'county', 0.5), (TID, 'cui', 'cui', 1.0), (R3, 'cui', 'cui', 1.0)):
        ky.execute("insert into key_columns values (?,?,?,'name',?,2)", [t, c, k, sh])
    for t, c, raw, k, v in ((RID2 + '/0/0', 'judet', 'Cluj', 'county', 'CJ'), (RID20 + '/0/0', 'judet', 'CLUJ', 'county', 'CJ'), (RID20 + '/0/0', 'judet', 'BIHOR', 'county', 'BH'), (RID20 + '/0/0', 'siruta', '54975.0', 'siruta', '54975'),
                            (R7, 'judet', 'Cluj', 'county', 'CJ'), (R7, 'judet', 'Iasi', 'county', 'IS'), (R7, 'moneda', 'RON', 'county', 'CJ'),
                            (R3, 'firma', 'Alfa', 'county', 'CJ'), (R4, 'denumire', 'Gama', 'county', 'CJ'), (R4, 'denumire', 'Delta', 'county', 'IS'),
                            (TID, 'cui', '100', 'cui', '100'), (TID, 'cui', '200', 'cui', '200'), (R3, 'cui', '100', 'cui', '100')):
        ky.execute('insert into key_values values (?,?,?,?,?)', [t, c, raw, k, v])
    ky.execute("insert into cui_names values (100, 'G100', 'Alfa Institutie', 'Cluj'), (999, 'G999', 'Alta', 'Iasi')")
    ky.execute("insert into refs values ('core-assets/judete.csv', '/x', 'abc', 42, '2026-12-08')")
    ky.close()


@unittest.skipUnless(HAVE, 'fastapi, duckdb, mcp or httpx missing')
class KeysTests(_Small):
    """P10e2: key columns (county, tax ID, SIRUTA) in describe, find_data, query, column_values and the REST keys endpoints."""
    MODE = 'p12b4'
    H = McpToolTests.H
    tool = McpToolTests.tool
    R7 = RID7 + '/0/0'

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        parsed, cat = make_fixture(cls.tmp.name)
        add_keys_catalog(parsed, cls.tmp.name)
        make_enrich(parsed, cls.MODE)
        add_keys(parsed, cls.tmp.name)
        cls.parsed = parsed
        cls.mod = load_api()
        cls.client = TestClient(cls.mod.create_app(parsed, cat, allowed_hosts=['testserver']))
        cls.client.__enter__()

    def test_describe_shows_keys(self):
        r = self.tool('describe', id=self.R7)
        by = {c['name']: c for c in r['columns']}
        self.assertEqual((by['judet']['key'], by['judet']['resolved_share'], by['judet']['county_codes']), ('county', 1.0, ['CJ', 'IS']))
        self.assertNotIn('key', by['suma'])
        r = self.tool('describe', id=SK, detail='columns')
        by = {c['name']: c for c in r['columns']}
        self.assertEqual((by['denumire']['key'], by['denumire']['key_files'], by['denumire']['resolved_share']), ('county', 2, 0.75))      # RID3 writes it as `firma`
        self.assertEqual(by['cui']['key'], 'cui')

    def test_find_data_county(self):
        ids = lambda r: {c['id'] for c in r['cards']}
        r = self.tool('find_data', county='Cluj', include_unchecked=True, limit=30)
        self.assertEqual(ids(r), {self.R7, RID20 + '/0/0', RID2 + '/0/0', SK})
        self.assertEqual(ids(self.tool('find_data', county='cj', include_unchecked=True, limit=30)), ids(r))      # a code or a name, folded
        self.assertEqual(r['key_filters'], {'county': 'CJ'})
        self.assertEqual(ids(self.tool('find_data', county='IS', include_unchecked=True, limit=30)), {self.R7, SK})
        self.assertEqual(ids(self.tool('find_data', cui='RO 100', include_unchecked=True, limit=30)), {TID, SK})
        self.assertEqual(ids(self.tool('find_data', cui=100, county='CJ', include_unchecked=True, limit=30)), {SK})
        self.assertEqual(self.tool('find_data', county='Atlantida')['code'], 'unknown_county')
        self.assertEqual(self.tool('find_data', cui='abc')['code'], 'bad_value')

    def test_query_county_filter_raw_values(self):
        a = self.tool('query', id=RID20 + '/0/0', county='CJ', columns=['judet', 'n'])         # this table writes CLUJ
        self.assertEqual(a['rows'], [['CLUJ', 7]])
        self.assertEqual((a['filters_applied'][0]['raw_values'], a['filters_applied'][0]['key']), (['CLUJ'], 'county'))
        b = self.tool('query', id=self.R7, county='Cluj', key_column='judet', columns=['judet', 'suma'])      # this one writes Cluj; the name resolves
        self.assertEqual(b['rows'], [['Cluj', 5]])
        self.assertEqual(self.tool('query', id=RID20 + '/0/0', county='IS')['row_count'], 0)
        self.assertEqual(self.tool('query', id=RID20 + '/0/0', county='B')['code'], 'unknown_county')
        r = self.tool('query', id=RID20 + '/0/0', siruta=54975, columns=['n'])               # a DOUBLE column holds 54975.0
        self.assertEqual(r['rows'], [[7]])
        self.assertEqual(self.tool('query', id=TID, cui='RO 200', columns=['firma'])['rows'], [['Beta SA']])         # a BIGINT column
        self.assertEqual(self.tool('query', id=TID, county='CJ')['code'], 'no_key_column')
        self.assertIn('firma', self.tool('query', id=TID, county='CJ')['hint'])

    def test_query_county_in_series(self):
        r = self.tool('query', id=SK, county='CJ', members='all', totals='include', columns=['denumire', 'table_id'], sort='denumire', lang='en')
        self.assertEqual([x[0] for x in r['rows']], ['Alfa', 'Gama'])           # RID3 writes it in `firma`, RID4 in `denumire`
        self.assertEqual(r['filters_applied'][0]['files_with_value'], 2)
        self.assertTrue(any('have no county column' in c for c in r['caveats']))
        r = self.tool('query', id=SK, county='IS', members='all', columns=['denumire'])
        self.assertEqual(r['rows'], [['Delta']])

    def test_query_two_county_columns_refused(self):
        r = self.tool('query', id=self.R7, county='CJ')
        self.assertEqual(r['code'], 'key_column_needed')
        self.assertIn('judet', r['reason'])
        self.assertIn('moneda', r['reason'])
        self.assertEqual(self.tool('query', id=self.R7, county='CJ', key_column='moneda', columns=['moneda'])['rows'], [['RON']])

    def test_column_values_shows_codes(self):
        r = self.tool('column_values', id=RID20 + '/0/0', column='judet')
        self.assertEqual({v['value']: v['code'] for v in r['values']}, {'CLUJ': 'CJ', 'BIHOR': 'BH'})
        self.assertEqual(r['key'], 'county')
        self.assertNotIn('code', self.tool('column_values', id=self.R7, column='suma')['values'][0])

    def test_keys_cui_endpoint(self):
        r = self.client.get('/v1/keys/cui/RO100').json()
        self.assertEqual((r['value'], r['tables'], r['series']), ('100', 1, 1))
        self.assertEqual({i['id'] for i in r['items']}, {TID, SK})
        self.assertEqual(r['institution'], {'name': 'Alfa Institutie', 'county': 'Cluj', 'institutie_id': 'G100'})
        self.assertEqual(r['names_source'], 'Institution names: institutii-publice (org.gov2.ro)')
        self.assertTrue(all(i['link'].startswith('/v1/') for i in r['items']))
        r = self.client.get('/v1/keys/cui/200').json()
        self.assertNotIn('institution', r)                    # the tax ID has no name in the list
        self.assertEqual(self.client.get('/v1/keys/cui/abc').status_code, 400)
        c = self.client.get('/v1/keys/county/Cluj').json()
        self.assertEqual((c['value'], c['tables'], c['series']), ('CJ', 3, 1))
        self.assertEqual([i['id'] for i in self.client.get('/v1/keys/county/CJ?tier=B').json()['items']], [RID2 + '/0/0'])       # tier filter
        self.assertEqual(self.client.get('/v1/keys/county/ZZ').status_code, 404)


@unittest.skipUnless(HAVE, 'fastapi, duckdb, mcp or httpx missing')
class NoKeysTests(_Small):
    """P10e2: without keys.duckdb the API works as before, and the key arguments say that the keys are not available."""
    H = McpToolTests.H
    tool = McpToolTests.tool

    def test_api_without_keys_file(self):
        self.assertFalse(self.client.get('/v1/health').json()['keys'])
        self.assertEqual(self.tool('query', id=TID, county='CJ')['code'], 'keys_unavailable')
        self.assertEqual(self.tool('find_data', cui=100)['code'], 'keys_unavailable')
        self.assertEqual(self.client.get('/v1/keys/county/CJ').status_code, 404)
        self.assertEqual(self.tool('query', id=TID, aggregates=[{'fn': 'count'}])['rows'], [[3]])        # the rest works
        self.assertNotIn('key', self.tool('describe', id=TID)['columns'][1])


@unittest.skipUnless(HAVE, 'fastapi, duckdb, mcp or httpx missing')
class KeysBundleTests(unittest.TestCase):
    def test_bundle_copies_keys(self):
        with tempfile.TemporaryDirectory() as d:
            parsed, cat = make_fixture(d)
            add_keys_catalog(parsed, d)
            make_enrich(parsed, 'p12b4')
            add_keys(parsed, d)
            out = os.path.join(d, 'bundle')
            load_bundle_tool().build(parsed, out)
            ky = duckdb.connect(os.path.join(out, 'keys.duckdb'), read_only=True)
            kept = {r[0] for r in duckdb.connect(os.path.join(out, 'catalog.duckdb'), read_only=True).execute('select table_id from tables').fetchall()}
            self.assertNotIn(RID2 + '/0/0', kept)         # tier B, in no series
            self.assertEqual({r[0] for r in ky.execute('select table_id from key_columns').fetchall()} - kept, set())
            self.assertEqual({r[0] for r in ky.execute('select table_id from key_values').fetchall()} - kept, set())
            self.assertGreater(ky.execute('select count(*) from key_values').fetchone()[0], 0)
            self.assertEqual(ky.execute('select count(*) from key_values').fetchone()[0], 12)      # 13 rows, one of a table out of the bundle
            self.assertEqual(ky.execute('select cui from cui_names').fetchall(), [(100,)])      # the tax ID 999 is in no bundled table
            self.assertEqual(ky.execute('select count(*) from refs').fetchone()[0], 1)
            ky.close()
