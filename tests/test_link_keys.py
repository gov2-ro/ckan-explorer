"""Tests for link-keys.py. They use the reference files of core-assets when present, and a tiny parsed folder in a temp dir.
They skip when duckdb is missing."""
import importlib.util, os, tempfile, unittest

try:
    import duckdb
    HAVE = True
except ImportError:
    HAVE = False

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE = os.path.abspath(os.path.join(ROOT, '..', '..', 'core-assets'))
GEO = os.path.join(CORE, 'data', 'geo')
INST = os.path.abspath(os.path.join(ROOT, '..', '..', 'institutii-publice', 'data', 'consolidated', 'institutii.csv'))
spec = importlib.util.spec_from_file_location('link_keys', os.path.join(ROOT, 'link-keys.py'))
lk = importlib.util.module_from_spec(spec) if HAVE else None
if HAVE:
    spec.loader.exec_module(lk)

NEED = unittest.skipUnless(HAVE and os.path.isdir(GEO) and os.path.exists(INST), 'needs duckdb, core-assets and institutii-publice')


@NEED
class LinkKeysTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.refs = lk.Refs(GEO, INST)

    def test_county_values_resolve(self):
        r = self.refs
        cases = {'CJ': 'CJ', 'B': 'B', 'Cluj': 'CJ', 'CLUJ': 'CJ', 'cluj': 'CJ', 'Jud. Cluj': 'CJ', 'Judetul Cluj': 'CJ',
                 'JUDEŢUL CLUJ': 'CJ', 'Mun. Bucuresti': 'B', 'Municipiul București': 'B', 'Bucuresti': 'B', 'Sector 3': 'B',
                 'Sectorul 6': 'B', 'MUN. BUC.': 'B', 'Caraş-Severin': 'CS', 'Caraș Severin': 'CS', 'Bistriţa-Năsăud': 'BN', 'Timiş': 'TM',
                 'CARA?-SEVERIN': 'CS', 'Cara\ufffd-Severin': 'CS', 'BIHO?': 'BH', 'C?': None, '??': None, 'JUD. ?': None,
                 'Ţ': None, 'Sector 7': None, 'Cluj-Napoca': None, 'foo': None, '': None}
        for raw, want in cases.items():
            self.assertEqual(r.county(raw), want, raw)
        # a number resolves only when the caller allows it (a column named like a county)
        self.assertIsNone(r.county('12'))
        self.assertEqual(r.county('12', allow_number=True), 'CJ')
        self.assertEqual(r.county('12.0', allow_number=True), 'CJ')
        self.assertEqual(r.county('40', allow_number=True), 'B')

    def test_cui_control_digit(self):
        c = self.refs.cui
        self.assertEqual(c('4305857'), 4305857)
        self.assertEqual(c('RO 4305857'), 4305857)
        self.assertEqual(c('ro4305857'), 4305857)
        self.assertEqual(c('12345674.0'), 12345674)
        self.assertEqual(c(' 1767070 '), 1767070)
        self.assertIsNone(c('4305858'))
        self.assertIsNone(c('12345675'))
        self.assertIsNone(c('1'))          # too short
        self.assertIsNone(c('12345678901'))  # too long
        self.assertIsNone(c('abc'))

    def test_detection_thresholds(self):
        r = self.refs
        good = ['Cluj', 'Alba', 'Arad', 'Bihor', 'Dolj', 'Gorj', 'Iasi', 'Olt', 'Sibiu', 'Tulcea']
        base = good * 2   # 10 distinct
        names = ['Cluj', 'Alba', 'Arad', 'Bihor', 'Dolj', 'Gorj', 'Iasi', 'Olt', 'Sibiu', 'Tulcea', 'Mures', 'Bacau', 'Brasov',
                 'Buzau', 'Calarasi', 'Covasna', 'Galati', 'Harghita', 'Ilfov', 'Neamt']
        v95 = names[:19] + ['Atlantida']       # 19 of 20 resolve: 95%
        v80 = names[:16] + ['x1', 'x2', 'x3', 'x4']   # 16 of 20: 80%
        # by values (column name says nothing)
        self.assertEqual(lk.detect(r, 'county', 'unitate', 'VARCHAR', v95)[0], 'values')
        self.assertIsNone(lk.detect(r, 'county', 'unitate', 'VARCHAR', v80))
        # fewer than 10 distinct values: no values method
        self.assertIsNone(lk.detect(r, 'county', 'unitate', 'VARCHAR', good[:9]))
        # by name: 90% is enough
        self.assertEqual(lk.detect(r, 'county', 'judet', 'VARCHAR', v95)[0], 'name')
        self.assertEqual(lk.detect(r, 'county', 'judet', 'VARCHAR', names[:18] + ['x', 'y'])[0], 'name')
        self.assertIsNone(lk.detect(r, 'county', 'judet', 'VARCHAR', v80))
        # numbers: only in a column named like a county
        nums = [str(i) for i in range(1, 21)]
        self.assertEqual(lk.detect(r, 'county', 'cod_judet', 'BIGINT', nums)[0], 'name')
        self.assertIsNone(lk.detect(r, 'county', 'valoare', 'BIGINT', nums))
        # tax ID: 80%
        ok = ['4305857', '1767070', '12345674', 'RO 4331007', '4331031']
        self.assertEqual(lk.detect(r, 'cui', 'cui', 'VARCHAR', ok[:4] + ['4305858'])[0], 'name')     # 80%
        self.assertIsNone(lk.detect(r, 'cui', 'cui', 'VARCHAR', ok[:3] + ['4305858', '1111111']))      # 60%
        self.assertIsNone(lk.detect(r, 'cui', 'altceva', 'VARCHAR', ok))                              # no values method
        # SIRUTA
        self.assertEqual(lk.detect(r, 'siruta', 'siruta', 'BIGINT', ['1017', '1026', '1035', '1044', '999999'])[0], 'name')

    def test_output_tables(self):
        with tempfile.TemporaryDirectory() as d:
            parsed = os.path.join(d, 'parsed')
            os.makedirs(os.path.join(parsed, 'tables', 'r1'))
            os.makedirs(os.path.join(parsed, 'tables', 'r2'))
            con = duckdb.connect(os.path.join(parsed, 'catalog.duckdb'))
            con.execute('create table tables(table_id varchar, parquet_path varchar)')
            counties = ['Cluj', 'Alba', 'Arad', 'Bihor', 'Dolj', 'Gorj', 'Iasi', 'Olt', 'Sibiu', 'Tulcea']
            mem = duckdb.connect()
            # r1: a county column by name, a tax-ID column, a total row that must be left out
            mem.execute("create table t as select * from (values ('CLUJ', 'RO 4305857', false), ('Alba', '1767070', false), "
                        "('TOTAL', '999', true)) v(judet, cod, _total)")
            mem.execute("create table t2 as select * from (values ('CLUJ', 'RO 4305857', false), ('Alba', '1767070', false), "
                        "('TOTAL', '999', true)) v(judet, cui, _total)")
            mem.execute("copy t2 to '%s'" % os.path.join(parsed, 'tables', 'r1', '0-0.parquet'))
            # r2: a county column found by its values only
            mem.execute("create table u as select * from (values %s) v(unitate, n)" % ', '.join("('%s', %d)" % (c, i) for i, c in enumerate(counties)))
            mem.execute("copy u to '%s'" % os.path.join(parsed, 'tables', 'r2', '0-0.parquet'))
            con.execute("insert into tables values ('r1/0/0', 'tables/r1/0-0.parquet'), ('r2/0/0', 'tables/r2/0-0.parquet')")
            con.close()
            en = duckdb.connect(os.path.join(parsed, 'enrich.duckdb'))
            en.execute("create table table_class(table_id varchar, tier varchar)")
            en.execute("insert into table_class values ('r1/0/0', 'A'), ('r2/0/0', 'B')")
            en.close()
            out = lk.run(parsed, CORE, INST, tiers=['A', 'B', 'C'])
            self.assertEqual(os.path.basename(out), 'keys.duckdb')
            self.assertEqual(sorted(os.listdir(parsed)), ['catalog.duckdb', 'enrich.duckdb', 'keys.duckdb', 'tables'])
            k = duckdb.connect(out, read_only=True)
            cols = lambda t: [r[0] for r in k.execute('describe ' + t).fetchall()]
            self.assertEqual(cols('key_columns'), ['table_id', 'column', 'key', 'method', 'resolved_share', 'distinct_values'])
            self.assertEqual(cols('key_values'), ['table_id', 'column', 'raw', 'key', 'value'])
            self.assertEqual(cols('cui_names'), ['cui', 'institutie_id', 'name', 'county'])
            self.assertEqual(cols('refs'), ['source', 'path', 'sha1', 'rows', 'read_at'])
            kc = {(r[0], r[1], r[2]): r[3:] for r in k.execute('select * from key_columns').fetchall()}
            self.assertEqual(kc[('r1/0/0', 'judet', 'county')][0], 'name')
            self.assertEqual(kc[('r1/0/0', 'judet', 'county')][2], 2)     # the total row is left out
            self.assertEqual(kc[('r1/0/0', 'cui', 'cui')][0], 'name')
            self.assertEqual(kc[('r2/0/0', 'unitate', 'county')][0], 'values')
            kv = set(k.execute("select raw, value from key_values where table_id = 'r1/0/0' and key = 'county'").fetchall())
            self.assertEqual(kv, {('CLUJ', 'CJ'), ('Alba', 'AB')})
            self.assertEqual(k.execute("select count(*) from key_values where raw = 'TOTAL' or raw = '999'").fetchone()[0], 0)
            self.assertEqual(k.execute("select count(*) from refs").fetchone()[0], 4)
            self.assertGreaterEqual(k.execute("select count(*) from cui_names where cui = 1767070").fetchone()[0], 1)


if __name__ == '__main__':
    unittest.main()
