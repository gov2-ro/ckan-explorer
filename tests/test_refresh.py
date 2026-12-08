"""Tests for tools/refresh.py and tools/check-ground-truth.py. No network. They skip when duckdb is missing."""
import contextlib, importlib.util, io, json, os, tempfile, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, file))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


rf = load('refresh', 'tools/refresh.py')
try:
    import duckdb
    gt = load('check_ground_truth', 'tools/check-ground-truth.py')
except ImportError:
    duckdb = None


def run_main(args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = rf.main(args)
    return rc, buf.getvalue()


class RefreshTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.out = os.path.join(self.tmp, 'new')
        self.args = ['--base', os.path.join(self.tmp, 'base'), '--out', self.out, '--bundle', os.path.join(self.tmp, 'b')]

    def test_dry_run_prints_all_steps(self):
        rc, text = run_main(self.args + ['--fetch', '--mirror', '--dry-run'])
        self.assertEqual(rc, 0)
        for n, name in rf.NAMES.items():
            self.assertIn('step %d %s' % (n, name), text)
        for s in ('fetch-datasets.py', 'mirror-files.py', '--dry-run', 'parse-tables.py', 'enrich-catalog.py',
                  'link-keys.py', 'build-value-index.py', 'check-ground-truth.py', 'quality-report.py', 'build-bundle.py'):
            self.assertIn(s, text)
        self.assertFalse(os.path.exists(self.out))

    def test_stops_when_out_exists(self):
        os.makedirs(self.out)
        rc, text = run_main(self.args)
        self.assertEqual(rc, 2)
        self.assertIn('--out exists', text)

    def test_mirror_request_cap(self):
        cat = os.path.join(self.tmp, 'c.jsonl')
        rs = [dict(id='r%d' % i, url='http://x/%d.csv' % i, format='CSV', created='2025-01-01T00:00:00',
                   last_modified='2025-01-02', size=5) for i in range(3)]
        open(cat, 'w').write(json.dumps(dict(id='p', resources=rs)) + '\n')
        mir = os.path.join(self.tmp, 'mir'); os.makedirs(mir)
        # r0 is unchanged in the manifest, so 2 files remain to fetch
        open(os.path.join(mir, 'manifest.jsonl'), 'w').write(json.dumps(dict(
            resource_id='r0', status='ok', last_modified='2025-01-02', size=5)) + '\n')
        self.assertEqual(rf.count_to_fetch(cat, mir), (2, 3))
        a = rf.argparse.Namespace(base=self.tmp, out=self.out, bundle=self.tmp, fetch=False, mirror=True,
                                  max_requests=1, from_step=3, dry_run=False, debug=False, python='python3',
                                  mirror_dir=mir, core_assets='', institutii='')
        os.makedirs(self.out)
        r = rf.Run(a); r.catalog = cat
        calls = []
        with mock.patch.object(rf.Run, 'exec', lambda self, n, cmd, logf: (calls.append(cmd), (0, 0.0))[1]), \
                contextlib.redirect_stdout(io.StringIO()):
            rc = r.run()
        self.assertEqual(rc, 4)
        self.assertEqual(len(calls), 1)  # only the dry run ran; the real fetch did not
        self.assertEqual(json.load(open(os.path.join(self.out, 'refresh.json')))['steps']['3']['to_fetch'], 2)


@unittest.skipUnless(duckdb, 'needs duckdb')
class GroundTruthTest(unittest.TestCase):
    def test_ground_truth_compare(self):
        tmp = tempfile.mkdtemp()
        for name, vals in (('a', (1, 2, 3)), ('b', (1, 2, 4))):
            os.makedirs(os.path.join(tmp, name, 'tables'))
            duckdb.connect().execute("copy (select * from (values %s) t(x)) to '%s' (format parquet)" % (
                ', '.join('(%d)' % v for v in vals), os.path.join(tmp, name, 'tables', 't.parquet')))
        sql = "select sum(x) from read_parquet('tables/t.parquet')"
        qs = [dict(id='q1', ground_truth_sql=sql), dict(id='q2', ground_truth_sql="select count(*) from read_parquet('tables/t.parquet')"),
              dict(id='q3'), dict(id='q4', ground_truth_sql="select * from read_parquet('tables/none.parquet')")]
        same, changed, _, _ = gt.compare(os.path.join(tmp, 'a'), os.path.join(tmp, 'b'), qs)
        self.assertEqual(changed, ['q1'])
        self.assertEqual(same, ['q2', 'q3', 'q4'])
        qf = os.path.join(tmp, 'q.json'); json.dump(qs, open(qf, 'w'))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = gt.main(['--base', os.path.join(tmp, 'a'), '--new', os.path.join(tmp, 'b'), '--questions', qf])
        self.assertEqual(rc, 1)
        self.assertIn('questions 4 | same 3 | changed 1', buf.getvalue())


if __name__ == '__main__':
    unittest.main()
