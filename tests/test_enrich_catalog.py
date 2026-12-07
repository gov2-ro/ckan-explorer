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
        self.assertEqual(s[0][2:5], (4, '2024-01', '2024-04'))
        self.assertRegex(s[0][0], r'^[0-9a-f]{10}$')
        self.assertEqual(s[0][5], 's_' + s[0][0])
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
        self.fx.add(rid(8), 'p7', 'org', 'Plati martie 2024', 'plati martie 2024 v2.xls', cols, [('A', 1), ('B', 2), ('C', 4)])
        _, en = self.fx.run()
        self.assertEqual(en.execute("select count(*) from series_members where list_contains(issues, 'duplicate_period')").fetchone()[0], 2)

    def keys(self, en):
        return {r[0]: r[1] for r in en.execute('select title, series_id from series').fetchall()}

    def test_series_id_stable_across_runs(self):
        self.month_series()
        st1, en = self.fx.run()
        k1 = self.keys(en)
        en.close()
        st2 = ec.run(self.fx.parsed, os.path.join(self.fx.parsed, '..', 'datasets.jsonl'))
        en = duckdb.connect(os.path.join(self.fx.parsed, 'enrich.duckdb'), read_only=True)
        self.assertEqual(self.keys(en), k1)
        self.assertEqual(st1['cache_hits'], 0)
        self.assertEqual(st2['cache_hits'], st2['tables'])         # the second run reads the cache

    def test_series_id_stable_when_member_added(self):
        self.month_series(months=(1, 2, 3))
        _, en = self.fx.run()
        k1 = self.keys(en)
        en.close()
        self.fx.con = duckdb.connect(os.path.join(self.fx.parsed, 'catalog.duckdb'))
        cols = [('Judet', 'judet', 'VARCHAR'), ('Numar total someri', 'numar_total_someri', 'BIGINT'), ('Rata somajului', 'rata_somajului', 'DOUBLE')]
        self.fx.add(rid(104), 'ds4', 'anofm', 'Șomajul înregistrat - aprilie 2024', 'Numărul șomerilor și rata - aprilie 2024', cols,
                    [('ALBA', 400, 4.0), ('ARAD', 360, 3.0), ('ARGES', 320, 2.0), ('BACAU', 280, 1.0)], sheet='csv')
        _, en = self.fx.run()
        self.assertEqual(en.execute('select members from series').fetchall(), [(4,)])
        self.assertEqual(self.keys(en), k1)

    def test_series_duplicate_and_repeated_content(self):
        cols = [('Judet', 'judet', 'VARCHAR'), ('Total', 'total', 'BIGINT')]
        a = [('A', 1), ('B', 2), ('C', 3), ('D', 4)]
        b = [('A', 5), ('B', 6), ('C', 7), ('D', 8)]
        t1 = self.fx.add(rid(21), 'q1', 'org', 'Plati ianuarie 2024', 'plati ianuarie 2024.xls', cols, a)
        t2 = self.fx.add(rid(22), 'q2', 'org', 'Plati februarie 2024', 'plati februarie 2024.xls', cols, a)       # other period, same rows
        t3 = self.fx.add(rid(23), 'q3', 'org', 'Plati martie 2024', 'plati martie 2024.xls', cols, b, created='2026-01-01T00:00:00')
        t4 = self.fx.add(rid(24), 'q4', 'org', 'Plati martie 2024', 'plati martie 2024 copie.xls', cols, b, created='2026-02-01T00:00:00')  # same period, same rows
        t5 = self.fx.add(rid(25), 'q5', 'org', 'Plati aprilie 2024', 'plati aprilie 2024.xls', cols, a)       # rows of an earlier period, not of the period before
        stats, en = self.fx.run()
        row = {r[0]: r[1:] for r in en.execute('select table_id, duplicate_of, issues from series_members').fetchall()}
        self.assertEqual(row[t4][0], t3)                      # the newer member points to the older one
        self.assertIsNone(row[t3][0])
        self.assertEqual(row[t2][1], ['repeated_content'])    # the later period keeps its rows and gets the issue
        self.assertEqual(row[t1][1], [])
        self.assertEqual(row[t5][1], [])                      # P12a3: only the period just before counts
        self.assertNotIn('duplicate_period', row[t3][1] + row[t4][1])
        self.assertEqual(en.execute('select dup_content, repeated from series').fetchone(), (1, 1))
        self.assertEqual(stats['repeated_any'], 2)            # t2 and t5 (reported, not stored)

    def titled_series(self, months, title, first=100):
        cols = [('Judet', 'judet', 'VARCHAR'), ('Numar total someri', 'numar_total_someri', 'BIGINT'), ('Rata somajului', 'rata_somajului', 'DOUBLE')]
        names = ['ianuarie', 'februarie', 'martie', 'aprilie', 'mai']
        tids = []
        for m in months:
            rows = [('ALBA', 100 * m, 4.0), ('ARAD', 90 * m, 3.0), ('ARGES', 80 * m, 2.0), ('BACAU', 70 * m, 1.0)]
            tids.append(self.fx.add(rid(first + m), 'ds%d_%s' % (m, title[:3]), 'anofm', '%s - %s 2024' % (title, names[m - 1]),
                                    'Numar - %s 2024' % names[m - 1], cols, rows, sheet='csv'))
        return tids

    def second_run(self, keys_from):
        self.fx.con.close()
        stats = ec.run(self.fx.parsed, os.path.join(self.fx.parsed, '..', 'datasets.jsonl'), keys_from=keys_from)
        return stats, duckdb.connect(os.path.join(self.fx.parsed, 'enrich.duckdb'), read_only=True)

    def add_later(self, months, title):
        self.fx.con = duckdb.connect(os.path.join(self.fx.parsed, 'catalog.duckdb'))
        self.titled_series(months, title)
        self.fx.con.close()
        with open(os.path.join(self.fx.parsed, '..', 'datasets.jsonl'), 'w') as fh:
            for d in self.fx.datasets.values():
                fh.write(json.dumps(d) + '\n')

    def keep_keys_file(self):
        import shutil
        dst = os.path.join(self.tmp.name, 'old-series-keys.csv')
        shutil.copy(os.path.join(self.fx.parsed, 'series-keys.csv'), dst)
        return dst

    def test_series_key_kept_when_older_member_added(self):
        # the older member has a shorter title: the title words that all members share change, so the hash key changes
        self.titled_series((2, 3, 4), 'Somaj inregistrat national')
        _, en = self.fx.run()
        k1 = self.keys(en)
        en.close()
        old = self.keep_keys_file()
        self.add_later((1,), 'Somaj inregistrat')
        _, en = self.second_run(None)
        self.assertNotEqual(self.keys(en), k1)                  # without --keys-from the key moves
        en.close()
        _, en = self.second_run(old)
        self.assertEqual(en.execute('select members from series').fetchall(), [(4,)])
        self.assertEqual(self.keys(en), k1)

    def test_series_key_kept_when_title_word_changes(self):
        self.titled_series((1, 2, 3), 'Somaj inregistrat national')
        _, en = self.fx.run()
        k1 = self.keys(en)
        en.close()
        old = self.keep_keys_file()
        self.add_later((4,), 'Somaj inregistrat regional')       # a newer member with another word
        stats, en = self.second_run(None)
        self.assertNotEqual(self.keys(en), k1)
        en.close()
        stats, en = self.second_run(old)
        self.assertEqual(self.keys(en), k1)
        self.assertEqual((stats['keys_old'], stats['keys_kept']), (1, 1))

    def test_series_key_new_when_no_overlap(self):
        self.titled_series((1, 2, 3), 'Somaj inregistrat national')
        _, en = self.fx.run()
        k1 = self.keys(en)
        en.close()
        old = os.path.join(self.tmp.name, 'other-keys.csv')      # an old key whose members are not in this run, and one that holds 1 of 4
        with open(old, 'w') as fh:
            fh.write('series_id,table_id,first_seen\nabcdef0123,gone/0/0,2026-01-01\nabcdef0124,%s/0/0,2026-01-01\n' % rid(101) +
                     ''.join('abcdef0124,gone%d/0/0,2026-01-01\n' % i for i in range(3)))
        stats, en = self.second_run(old)
        self.assertEqual(self.keys(en), k1)                      # the hash key of this run
        self.assertEqual(stats['keys_kept'], 0)
        self.assertEqual(sorted(stats['keys_lost']), ['members split: no series holds half of them', 'no member left (not in a series now)'])

    def test_large_series_is_written_to_one_parquet_file(self):
        old = ec.MAT_MIN
        ec.MAT_MIN = 3
        try:
            self.month_series(months=(3, 1, 2))
            _, en = self.fx.run()
        finally:
            ec.MAT_MIN = old
        key = en.execute('select series_id from series').fetchone()[0]
        path = os.path.join(self.fx.parsed, 'series', 's_%s.parquet' % key)
        self.assertTrue(os.path.isfile(path))
        got = duckdb.connect().execute("select period, count(*), min(numar_total_someri) from read_parquet('%s') group by 1 order by 1" % path).fetchall()
        self.assertEqual(got, [('2024-01', 4, 70), ('2024-02', 4, 140), ('2024-03', 4, 210)])
        first = duckdb.connect().execute("select period from read_parquet('%s') limit 1" % path).fetchone()[0]
        self.assertEqual(first, '2024-01')
        self.assertEqual(en.execute('select materialized from series').fetchone()[0], True)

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

    def test_tier_a_rules_look_at_what_the_column_holds(self):
        base = [('Judet', 'judet', 'VARCHAR'), ('Total', 'total', 'BIGINT')]
        rows = [('A', 1), ('B', 2), ('C', 3), ('D', 4)]
        ok = self.fx.add(rid(31), 'z1', 'o1', 'Plati', 'a.xls', base, rows, sheet='a')
        # header taken from a data row: names such as c_91 and r_3168
        bad = self.fx.add(rid(32), 'z2', 'o2', 'Registru', 'b.xls',
                          [('91.', 'c_91', 'VARCHAR'), ('R 3168', 'r_3168', 'VARCHAR'), ('11.04.1996', 'c_11_04_1996', 'VARCHAR')],
                          [('92.', 'R 2310', 'x'), ('93.', 'R 2994', 'y'), ('94.', 'H09150', 'z'), ('95.', 'N 04896', 'w')], sheet='b')
        # a lost header cell that holds data, and a col_N that holds a row counter (harmless)
        lost = self.fx.add(rid(33), 'z3', 'o3', 'Costuri', 'c.xls', [('', 'col_1', 'VARCHAR'), ('Cost', 'cost', 'DOUBLE')],
                           [('Alba', 1.5), ('Arad', 2.5), ('Arges', 3.5), ('Bacau', 4.5)], sheet='c')
        counter = self.fx.add(rid(34), 'z4', 'o4', 'Lista', 'd.xls', [('', 'col_1', 'BIGINT'), ('Judet', 'judet', 'VARCHAR'), ('Cost', 'cost', 'DOUBLE')],
                              [(1, 'Alba', 1.5), (2, 'Arad', 2.5), (3, 'Arges', 3.5), (4, 'Bacau', 4.5)], sheet='d')
        # damaged encoding, amounts stored as text, a leading column that is mostly blank
        dmg = self.fx.add(rid(35), 'z5', 'o5', 'Populatie', 'e.xls', [('Judet', 'judet', 'VARCHAR'), ('Popula?ie', 'popula_ie', 'BIGINT')], rows, sheet='e')
        amt = self.fx.add(rid(36), 'z6', 'o6', 'Plati', 'f.xls', [('Beneficiar', 'beneficiar', 'VARCHAR'), ('Suma', 'suma', 'VARCHAR')],
                          [('A', '210519.75'), ('B', '-'), ('C', '1905000.47'), ('D', '353167.55')], sheet='f')
        blank = self.fx.add(rid(37), 'z7', 'o7', 'Personal', 'g.xls',
                            [('Clasificatie', 'clasificatie', 'VARCHAR'), ('Luna', 'luna', 'VARCHAR'), ('Ziua', 'ziua', 'VARCHAR'), ('Suma', 'suma', 'DOUBLE')],
                            [('10.01', 'Ianuarie', '01', 5.0), (None, None, '10', 6.0), (None, None, '11', 7.0), (None, None, '12', 8.0), (None, None, '13', 9.0)], sheet='g')
        code = self.fx.add(rid(38), 'z8', 'o8', 'Coduri', 'h.xls', [('Cod', 'cod', 'VARCHAR'), ('Denumire', 'denumire', 'VARCHAR'), ('An', 'an', 'BIGINT')],
                           [('01', 'Alfa', 2020), ('02', 'Beta', 2021), ('10', 'Gama', 2022), ('20', 'Delta', 2023)], sheet='h')
        _, en = self.fx.run()
        tiers = {t: en.execute('select tier, reasons from table_class where table_id=?', [t]).fetchone() for t in (ok, bad, lost, counter, dmg, amt, blank, code)}
        self.assertEqual(tiers[ok][0], 'A')
        self.assertEqual(tiers[counter][0], 'A')                 # a counter in col_1 is harmless
        self.assertEqual(tiers[code][0], 'A')                    # codes with a leading zero are not amounts
        for t in (bad, lost, dmg, amt, blank):
            self.assertEqual(tiers[t][0], 'B', tiers[t])
        self.assertIn('data', ' '.join(tiers[bad][1]))
        self.assertIn('no header', ' '.join(tiers[lost][1]))
        self.assertIn('lost letter', ' '.join(tiers[dmg][1]))
        self.assertIn('amounts as text', ' '.join(tiers[amt][1]))
        self.assertIn('mostly blank', ' '.join(tiers[blank][1]))

    def test_period_headers_make_a_layout_table(self):
        cols = [('Indicator', 'indicator', 'VARCHAR')] + [('Trim. %s %d' % (q, y), 'trim_%s_%d' % (q.lower(), y), 'BIGINT')
                                                       for y in (2012, 2013) for q in ('I', 'II', 'III')]
        rows = [tuple(['Nr %d' % i] + [10 * i + j for j in range(6)]) for i in range(1, 6)]
        t = self.fx.add(rid(39), 'z9', 'o9', 'Cereri', 'i.xls', cols, rows, sheet='i')
        _, en = self.fx.run()
        self.assertEqual(self.klass(en, t)[:2], ('layout', 'B'))


if __name__ == '__main__':
    unittest.main()
