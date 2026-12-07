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

    def test_mcp_lists_four_tools(self):
        h = {'Accept': 'application/json, text/event-stream'}
        r = self.client.post('/mcp', json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}, headers=h)
        self.assertEqual(sorted(t['name'] for t in r.json()['result']['tools']), ['describe_table', 'query_rows', 'run_sql', 'search_tables'])
        r = self.client.post('/mcp', headers=h, json={'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                                                    'params': {'name': 'query_rows', 'arguments': {'table_id': TID, 'filters': {'cui__gt': 100}}}})
        self.assertIn('Gama SRL', r.json()['result']['content'][0]['text'])

    def test_explorer_pages_served_with_csp(self):
        for path in ('/', '/dataset.html', '/table.html', '/sql.html', '/css/explorer.css', '/js/state.js', '/assets/gov2/gov2.css'):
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

    def test_column_values_rejects_unknown_column(self):
        u = '/v1/tables/%s/columns/%%s/values' % TID
        self.assertEqual(self.client.get(u % 'nope').status_code, 404)
        self.assertEqual(self.client.get(u % 'firma%22%20or%201=1').status_code, 404)
        self.assertEqual(self.client.get(u % 'firma' + '?limit=9999').status_code, 400)
        self.assertEqual(self.client.get('/v1/tables/%s/9/9/columns/firma/values' % RID).status_code, 404)


if __name__ == '__main__':
    unittest.main()
