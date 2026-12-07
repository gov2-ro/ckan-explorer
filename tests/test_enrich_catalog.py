"""Tests for enrich-catalog.py. They build a tiny parsed folder in a temp dir. They skip when duckdb is missing."""
import importlib.util, json, os, tempfile, unittest

try:
    import duckdb
    HAVE = True
except ImportError:
    HAVE = False

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location('enrich', os.path.join(ROOT, 'enrich-catalog.py'))
ec = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ec)

SCHEMA = """
create table resources(resource_id varchar primary key, package_id varchar, organization varchar, declared_format varchar,
  real_format varchar, bytes bigint, sha256 varchar, status varchar, error varchar, parser_version integer, parsed_at varchar);
create table tables(table_id varchar primary key, resource_id varchar, sheet_index integer, sheet_name varchar, table_index integer,
  header_first integer, header_last integer, data_rows bigint, columns integer, confidence double, issues varchar[], reasons varchar[],
  notes varchar, parquet_path varchar);
create table columns(table_id varchar, position integer, source_text varchar, name varchar, type varchar, empty_share double);
create table datapusher(resource_id varchar, table_id varchar, datapusher_fields varchar[], our_header varchar[], equal boolean, jaccard double);
"""
DUCK = {'VARCHAR': 'varchar', 'BIGINT': 'bigint', 'DOUBLE': 'double'}


class Fixture:
    """A parsed folder under construction. add() writes one table: Parquet file, catalog rows."""
    def __init__(self, d):
        self.parsed = os.path.join(d, 'parsed')
        os.makedirs(os.path.join(self.parsed, 'tables'))
        self.con = duckdb.connect(os.path.join(self.parsed, 'catalog.duckdb'))
        self.con.execute(SCHEMA)
        self.datasets = {}
        self.n = 0

    def add(self, rid, pkg, org, ds_title, res_name, cols, rows, sheet='Sheet1', sheet_index=0, table_index=0, conf=1.0, issues=(),
            created='2026-01-01T00:00:00'):
        """cols: [(source text, name, type)]; rows: list of tuples."""
        os.makedirs(os.path.join(self.parsed, 'tables', rid), exist_ok=True)
        rel = 'tables/%s/%d-%d.parquet' % (rid, sheet_index, table_index)
        defs = ', '.join('%s %s' % (n, DUCK[t]) for _, n, t in cols)
        self.con.execute('create temp table tmp(%s)' % defs)
        for r in rows:
            self.con.execute('insert into tmp values (%s)' % ','.join('?' * len(cols)), list(r))
        self.con.execute("copy tmp to '%s' (format parquet)" % os.path.join(self.parsed, rel))
        self.con.execute('drop table tmp')
        if not self.con.execute('select 1 from resources where resource_id=?', [rid]).fetchall():
            self.con.execute('insert into resources values (?,?,?,?,?,?,?,?,?,?,?)', [rid, pkg, org, 'XLS', 'xls', 1, 'x', 'ok', None, 2, '2026-12-07'])
        tid = '%s/%d/%d' % (rid, sheet_index, table_index)
        self.con.execute('insert into tables values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                         [tid, rid, sheet_index, sheet, table_index, 0, 0, len(rows), len(cols), conf, list(issues), [], '', rel])
        for i, (s, n, t) in enumerate(cols, 1):
            self.con.execute('insert into columns values (?,?,?,?,?,?)', [tid, i, s, n, t, 0.0])
        d = self.datasets.setdefault(pkg, {'id': pkg, 'name': pkg, 'title': ds_title, 'organization': {'name': org, 'title': org.upper()}, 'resources': []})
        d['resources'].append({'id': rid, 'name': res_name, 'created': created, 'url': 'https://data.gov.ro/x/download/f_%s.xls' % rid[:4], 'format': 'XLS'})
        return tid

    def run(self):
        self.con.close()
        path = os.path.join(self.parsed, '..', 'datasets.jsonl')
        with open(path, 'w') as fh:
            for d in self.datasets.values():
                fh.write(json.dumps(d) + '\n')
        stats = ec.run(self.parsed, path)
        return stats, duckdb.connect(os.path.join(self.parsed, 'enrich.duckdb'), read_only=True)


def rid(n):
    return '%08d-0000-0000-0000-000000000000' % n


@unittest.skipUnless(HAVE, 'duckdb missing')
class EnrichTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fx = Fixture(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def klass(self, en, tid):
        return en.execute('select kind, tier, translation_of, language from table_class where table_id=?', [tid]).fetchone()

    def test_kind_lookup_code_list(self):
        modes = [(1, 'Transport maritim'), (2, 'Transport feroviar'), (3, 'Transport rutier'), (4, 'Transport aerian'), (5, 'Trimiteri postale')]
        tid = self.fx.add(rid(1), 'p1', 'ins', 'Anexa 1', 'anexa.xls', [('Cod', 'cod', 'BIGINT'), ('Denumire', 'denumire', 'VARCHAR')], modes,
                          sheet='Nomenclator transport')
        _, en = self.fx.run()
        self.assertEqual(self.klass(en, tid)[:2], ('lookup', 'A'))

    def test_kind_fragment_headerless(self):
        cols = [('', 'col_1', 'VARCHAR'), ('', 'col_2', 'BIGINT')]
        tid = self.fx.add(rid(2), 'p2', 'ins', 'Buget', 'b.xls', cols, [('a', 1), ('b', 2), ('c', 3), ('d', 4)], conf=0.1, issues=['no_header'])
        tid2 = self.fx.add(rid(3), 'p3', 'ins', 'Buget', 'c.xls', [('An', 'an', 'BIGINT'), ('Suma', 'suma', 'DOUBLE')], [(2020, 1.5), (2021, 2.5)], sheet='x')
        _, en = self.fx.run()
        self.assertEqual(self.klass(en, tid)[:2], ('fragment', 'C'))
        self.assertEqual(self.klass(en, tid2)[:2], ('fragment', 'C'))       # two rows or fewer

    def test_data_table_is_tier_a_and_low_confidence_is_b(self):
        rows = [('Alba', 10, 1.5), ('Arad', 20, 2.5), ('Arges', 30, 3.5), ('Bacau', 40, 4.5)]
        cols = [('Judet', 'judet', 'VARCHAR'), ('Total', 'total', 'BIGINT'), ('Rata', 'rata', 'DOUBLE')]
        a = self.fx.add(rid(4), 'p4', 'anofm', 'Somaj', 's.csv', cols, rows)
        b = self.fx.add(rid(5), 'p5', 'anofm2', 'Alt somaj', 't.csv', cols, rows, conf=0.6)
        _, en = self.fx.run()
        self.assertEqual(self.klass(en, a)[:2], ('data', 'A'))
        self.assertEqual(self.klass(en, b)[:2], ('data', 'B'))
        reasons = en.execute('select reasons from table_class where table_id=?', [b]).fetchone()[0]
        self.assertTrue(any('confidence 0.60' in r for r in reasons))

    def test_translation_linked(self):
        cols_ro = [('Cod Incoterm', 'cod_incoterm', 'VARCHAR'), ('Semnificație cod Incoterm', 'semnificatie', 'VARCHAR')]
        cols_en = [('Code Incoterm', 'code_incoterm', 'VARCHAR'), ('Description of the Incoterm code', 'description', 'VARCHAR')]
        ro = self.fx.add(rid(6), 'p6', 'ins', 'Anexa', 'a.xls', cols_ro, [('EXW', 'franco fabrica'), ('FCA', 'franco transportator'), ('FAS', 'franco de-a lungul vasului')],
                         sheet_index=1, table_index=0)
        en_t = self.fx.add(rid(6), 'p6', 'ins', 'Anexa', 'a.xls', cols_en, [('EXW', 'ex-works'), ('FCA', 'free carrier'), ('FAS', 'free alongside ship')],
                           sheet_index=1, table_index=1)
        _, en = self.fx.run()
        self.assertEqual(self.klass(en, en_t)[2:], (ro, 'en'))
        self.assertEqual(self.klass(en, ro)[2], None)

    def month_series(self, org='anofm', months=(1, 2, 3, 4)):
        cols = [('Judet', 'judet', 'VARCHAR'), ('Numar total someri', 'numar_total_someri', 'BIGINT'), ('Rata somajului', 'rata_somajului', 'DOUBLE')]
        names = ['ianuarie', 'februarie', 'martie', 'aprilie', 'mai']
        tids = []
        for i, m in enumerate(months, 1):
            rows = [('ALBA', 100 * m, 4.0), ('ARAD', 90 * m, 3.0), ('ARGES', 80 * m, 2.0), ('BACAU', 70 * m, 1.0)]
            tids.append(self.fx.add(rid(100 + m), 'ds%d' % m, org, 'Șomajul înregistrat - %s 2024' % names[m - 1],
                                    'Numărul șomerilor și rata - %s 2024' % names[m - 1], cols, rows, sheet='csv'))
        return tids

    def test_series_across_datasets_with_month_periods(self):
        tids = self.month_series()
        _, en = self.fx.run()
        s = en.execute('select series_id, title, members, first_period, last_period, view from series').fetchall()
        self.assertEqual(len(s), 1)
        self.assertEqual(s[0][2:], (4, '2024-01', '2024-04', 's_1'))
        self.assertEqual(s[0][1], 'Șomajul înregistrat')
        got = dict(en.execute('select table_id, period from series_members').fetchall())
        self.assertEqual(got[tids[2]], '2024-03')
        self.assertEqual({r[0] for r in en.execute('select period_source from series_members').fetchall()}, {'resource_name'})

    def test_series_never_joins_across_organizations(self):
        self.month_series('anofm', (1, 2))
        self.month_series('other-org', (3, 4))
        _, en = self.fx.run()
        self.assertEqual(en.execute('select members from series order by organization').fetchall(), [(2,), (2,)])

    def test_duplicate_period_is_kept_and_flagged(self):
        cols = [('Judet', 'judet', 'VARCHAR'), ('Total', 'total', 'BIGINT')]
        rows = [('A', 1), ('B', 2), ('C', 3)]
        self.fx.add(rid(7), 'p7', 'org', 'Plati martie 2024', 'plati martie 2024.xls', cols, rows)
        self.fx.add(rid(8), 'p7', 'org', 'Plati martie 2024', 'plati martie 2024 v2.xls', cols, rows)
        _, en = self.fx.run()
        self.assertEqual(en.execute("select count(*) from series_members where list_contains(issues, 'duplicate_period')").fetchone()[0], 2)

    def test_period_from_quarter_words(self):
        for text, want in (('trimestrul II 2024', '2024-Q2'), ('T II 2024', '2024-Q2'), ('Plati TII 2026', '2026-Q2'), ('trim IV 2023', '2023-Q4'),
                           ('Raport semestrul I 2024', '2024-S1'), ('S2 2023', '2023-S2'), ('8 septembrie 2023', '2023-09-08'),
                           ('Alocatia octombrie 2022', '2022-10'), ('Statistica 10/2023', '2023-10'), ('Buget 2024', '2024'),
                           ('Datoria 2024 - 2020', None), ('fara perioada', None)):
            p = ec.parse_period(text)
            self.assertEqual(ec.fmt_period(p) if p else None, want, text)
        self.assertEqual(ec.extract_period([('resource_name', 'PUNCTE trim I 2024'), ('sheet_name', 'tr IV 2023')]), ('2024-Q1', 'resource_name'))
        self.assertEqual(ec.extract_period([('dataset_title', 'Plati in anul 2023'), ('sheet_name', 'Septembrie')]), ('2023-09', 'sheet_name'))
        self.assertEqual(ec.extract_period([('resource_name', 'fara')], '2025-06-01T10:00:00'), ('2025-06', 'created'))

    def test_series_tolerates_renamed_and_added_columns(self):
        base = [('Judet', 'judet', 'VARCHAR'), ('Proiecte cu finanțare din sumele aferente componentei', 'proiecte_cu_finantare_din_sumele_aferente', 'BIGINT'),
                ('Valoare', 'valoare', 'DOUBLE'), ('Beneficiari', 'beneficiari', 'BIGINT')]
        drift = [('Județ', 'judet', 'VARCHAR'), ('Proiectele cu finanțare din sume aferente componentei', 'proiectele_cu_finantare_din_sume_aferente', 'BIGINT'),
                 ('Valoarea', 'valoarea', 'DOUBLE'), ('Beneficiari', 'beneficiari', 'BIGINT'), ('Observații', 'observatii', 'VARCHAR')]
        rows = [('A', 1, 1.0, 5), ('B', 2, 2.0, 6), ('C', 3, 3.0, 7)]
        self.fx.add(rid(20), 'q1', 'mdrap', 'Programe ianuarie 2025', 'ian.xls', base, rows)
        self.fx.add(rid(21), 'q2', 'mdrap', 'Programe februarie 2025', 'feb.xls', drift, [r + ('x',) for r in rows])
        self.fx.add(rid(22), 'q3', 'mdrap', 'Programe martie 2025', 'mar.xls', drift, [r + ('x',) for r in rows])
        _, en = self.fx.run()
        self.assertEqual(en.execute('select members, cols_added, cols_removed, cols_renamed from series').fetchall(), [(3, 1, 0, 2)])
        canon = en.execute("select canonical, count(source_name), count(*) from series_columns group by 1 order by 1").fetchall()
        names = {c[0]: (c[1], c[2]) for c in canon}
        self.assertIn('proiectele_cu_finantare_din_sume_aferente', names)         # the newest form is the canonical name
        self.assertEqual(names['proiectele_cu_finantare_din_sume_aferente'], (3, 3))
        self.assertEqual(names['observatii'], (2, 3))                              # one member lacks the column
        self.assertEqual(en.execute('select count(*) from series_columns where source_name is null').fetchone()[0], 1)
        self.assertGreater(en.execute('select count(*) from series_columns where score < 1 and source_name is not null').fetchone()[0], 0)
        self.assertIn('renamed', ' '.join(en.execute('select drift_examples from series').fetchone()[0]))


if __name__ == '__main__':
    unittest.main()
