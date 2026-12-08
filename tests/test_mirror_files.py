import importlib.util, json, os, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

spec = importlib.util.spec_from_file_location('mirror_files', os.path.join(os.path.dirname(__file__), '..', 'mirror-files.py'))
mf = importlib.util.module_from_spec(spec); spec.loader.exec_module(mf)


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b'a,b\n1,2\n' if self.path.endswith('small.csv') else b'x' * 3000
        self.send_response(200); self.send_header('Content-Type', 'text/csv'); self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def res(i, **kw):
    r = dict(id=i, url='http://127.0.0.1:%d/%s/small.csv' % (PORT, i), format='CSV', created='2025-03-01T00:00:00',
             last_modified='2025-03-02', size=8)
    r.update(kw); return r


srv = HTTPServer(('127.0.0.1', 0), H); PORT = srv.server_port
threading.Thread(target=srv.serve_forever, daemon=True).start()


def catalog(tmp, pkgs):
    p = os.path.join(tmp, 'c.jsonl')
    with open(p, 'w') as f:
        for k, rs in pkgs.items():
            f.write(json.dumps(dict(id=k, resources=rs)) + '\n')
    return p


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_selection_by_dataset_since(self):
        c = catalog(self.tmp, {'new': [res('a'), res('b', created='2020-01-01', format='.xlsx')],
                               'old': [res('c', created='2020-01-01')],
                               'fmt': [res('d', format='PDF'), res('e')]})
        ids = [r['id'] for _, r in mf.select(c, '2025-01-01', {'csv', 'xlsx'}, 10)]
        self.assertEqual(ids, ['a', 'b', 'e'])

    def test_unknown_size_included_large_excluded(self):
        c = catalog(self.tmp, {'p': [res('a', size=None), res('b', size=11), res('c', size=10), res('d', size='')]})
        ids = [r['id'] for _, r in mf.select(c, '2025-01-01', {'csv'}, 10)]
        self.assertEqual(ids, ['a', 'c', 'd'])

    def test_too_large_stops_and_removes_part(self):
        dest = os.path.join(self.tmp, 'f.csv')
        rec = mf.fetch('http://127.0.0.1:%d/x/big.csv' % PORT, dest, 1000, [0])
        self.assertEqual(rec['status'], 'too_large')
        self.assertEqual(os.listdir(self.tmp), [])

    def test_http_upgraded_to_https(self):
        self.assertEqual(mf.upgrade_url('http://data.gov.ro/a/b.csv'), 'https://data.gov.ro/a/b.csv')
        self.assertEqual(mf.upgrade_url('http://example.org/a.csv'), 'http://example.org/a.csv')

    def run_main(self, c, out, *extra):
        return mf.main(['--catalog', c, '--out', out, '--sleep', '0', *extra])

    def test_incremental_skips_unchanged(self):
        c = catalog(self.tmp, {'p': [res('a')]})
        out = os.path.join(self.tmp, 'out')
        self.run_main(c, out); self.run_main(c, out)
        self.assertEqual(len(open(os.path.join(out, 'manifest.jsonl')).readlines()), 1)
        c = catalog(self.tmp, {'p': [res('a', last_modified='2026-01-01')]})
        self.run_main(c, out)
        self.assertEqual(len(open(os.path.join(out, 'manifest.jsonl')).readlines()), 2)

    def test_failed_is_skipped_unless_retry_failed(self):
        c = catalog(self.tmp, {'p': [res('big', url='http://127.0.0.1:%d/big/big.csv' % PORT, size=None)]})
        out = os.path.join(self.tmp, 'out')
        self.run_main(c, out, '--max-mb', '0.001')                     # 3,000 bytes > 1,048 bytes: too_large
        self.run_main(c, out, '--max-mb', '0.001')                     # unchanged catalog entry: no new request
        mpath = os.path.join(out, 'manifest.jsonl')
        self.assertEqual([json.loads(l)['status'] for l in open(mpath)], ['too_large'])
        self.run_main(c, out, '--max-mb', '0.001', '--retry-failed')   # asked again on purpose
        self.assertEqual(len(open(mpath).readlines()), 2)

    def test_manifest_record_fields(self):
        c = catalog(self.tmp, {'p': [res('a')]})
        out = os.path.join(self.tmp, 'out')
        self.run_main(c, out)
        m = json.loads(open(os.path.join(out, 'manifest.jsonl')).readline())
        self.assertEqual((m['status'], m['http_status'], m['bytes'], m['magic'], m['package_id']),
                         ('ok', 200, 8, b'a,b\n1,2\n'[:8].hex(), 'p'))
        for k in ('sha256', 'content_type', 'fetched', 'last_modified', 'size', 'url', 'resource_id'):
            self.assertIn(k, m)
        self.assertTrue(os.path.exists(os.path.join(out, 'a', 'small.csv')))


if __name__ == '__main__':
    unittest.main()
