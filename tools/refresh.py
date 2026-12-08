#!/usr/bin/env python3
"""P12d: one refresh command: catalog, files, parse, enrich, keys, index, checks, bundle.

Usage: python3 tools/refresh.py --base PARSED --out NEWPARSED --bundle BUNDLE [--fetch] [--mirror]
       [--max-requests 300] [--from-step N] [--dry-run] [--debug]

Steps: 1 preflight, 2 fetch, 3 mirror, 4 copy, 5 parse, 6 enrich, 7 link keys, 8 value index,
9 ground truth, 10 quality report, 11 bundle. Each step is a subprocess with its own log in --out.
--out must not exist (unless --from-step is more than 1). A failed step stops the run.
The base folder, data/data.gov.ro/ and the current bundle stay unchanged.
refresh.json in --out holds the command, exit code, time and key counts of each step.
"""
import argparse, datetime, importlib.util, json, os, shutil, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MIRROR = '/Volumes/geana/NAS-devbox/gov2/data.gov.ro-mirror'
CORE_ASSETS = '/Users/pax/devbox/gov2/core-assets'
INSTITUTII = '/Users/pax/devbox/gov2/institutii-publice/data/consolidated/institutii.csv'
BASE_CATALOG = os.path.join(ROOT, 'data/data.gov.ro/datasets.jsonl')
FIELDS = os.path.join(ROOT, 'data/data.gov.ro/fields.jsonl')
QUESTIONS = os.path.join(ROOT, 'eval/questions.json')
SKIP_COPY = ('keys.duckdb', 'valhay.duckdb')
NAMES = {1: 'preflight', 2: 'fetch', 3: 'mirror', 4: 'copy', 5: 'parse', 6: 'enrich', 7: 'link-keys',
         8: 'value-index', 9: 'ground-truth', 10: 'quality-report', 11: 'bundle'}


def load_mirror_module():
    spec = importlib.util.spec_from_file_location('mirror_files', os.path.join(ROOT, 'mirror-files.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def count_to_fetch(catalog, mirror, since='1900-01-01', formats='csv,xls,xlsx,ods', max_mb=10):
    """Files that mirror-files.py would request: selected and not unchanged in the manifest. No network."""
    m = load_mirror_module()
    items = m.select(catalog, since, set(formats.split(',')), int(max_mb * 1024 * 1024))
    last = m.load_manifest(os.path.join(mirror, 'manifest.jsonl'))
    return sum(1 for _, r in items if not m.unchanged(last.get(r['id']), r)), len(items)


class Run:
    def __init__(self, a):
        self.a = a
        self.py = a.python
        self.out = os.path.abspath(a.out)
        self.base = os.path.abspath(a.base)
        self.stamp = datetime.date.today().isoformat()
        self.state = {'steps': {}, 'counts': {}}
        self.statepath = os.path.join(self.out, 'refresh.json')
        if a.from_step > 1 and os.path.exists(self.statepath):
            self.state = json.load(open(self.statepath))
        self.fetch_dir = os.path.join(ROOT, 'data', 'data.gov.ro-' + self.state.get('date', self.stamp))
        self.state.setdefault('date', self.stamp)
        self.catalog = os.path.join(self.fetch_dir, 'datasets.jsonl') if a.fetch else BASE_CATALOG

    def log(self, *x):
        print(*x, flush=True)

    def commands(self, n):
        a, py = self.a, [self.py, '-I']
        dbg = ['--debug'] if a.debug else []
        mir = a.mirror_dir
        if n == 2:
            return [py + [os.path.join(ROOT, 'fetch-datasets.py'), 'https://data.gov.ro', '--out', self.fetch_dir + '/']]
        if n == 3:
            c = py + [os.path.join(ROOT, 'mirror-files.py'), '--catalog', self.catalog, '--out', mir, '--since', '1900-01-01']
            return [c + ['--dry-run'], c + ['--max-requests', str(a.max_requests)]]
        if n == 5:
            return [py + [os.path.join(ROOT, 'parse-tables.py'), '--files', mir, '--catalog', self.catalog,
                          '--out', self.out, '--fields', FIELDS] + dbg]
        if n == 6:
            return [py + [os.path.join(ROOT, 'enrich-catalog.py'), '--parsed', self.out, '--catalog', self.catalog,
                          '--keys-from', os.path.join(self.base, 'series-keys.csv')] + dbg]
        if n == 7:
            return [py + [os.path.join(ROOT, 'link-keys.py'), '--parsed', self.out, '--core-assets', a.core_assets,
                          '--institutii', a.institutii] + dbg]
        if n == 8:
            return [py + [os.path.join(ROOT, 'tools/build-value-index.py'), '--parsed', self.out, '--catalog', self.catalog]]
        if n == 9:
            return [py + [os.path.join(ROOT, 'tools/check-ground-truth.py'), '--base', self.base, '--new', self.out,
                          '--questions', QUESTIONS, '--json', os.path.join(self.out, 'ground-truth.json')]]
        if n == 10:
            return [py + [os.path.join(ROOT, 'tools/quality-report.py'), '--catalog', self.catalog,
                          '--manifest', os.path.join(mir, 'manifest.jsonl'), '--parsed', self.out,
                          '--evals', os.path.join(ROOT, 'eval/runs'), '--since', '1900-01-01',
                          '--out', os.path.join(self.out, 'quality.json')]]
        if n == 11:
            return [py + [os.path.join(ROOT, 'tools/build-bundle.py'), '--parsed', self.out, '--out', a.bundle]]
        return []

    def preflight(self):
        a = self.a
        errs = []
        for d in (os.path.dirname(self.out), os.path.dirname(os.path.abspath(a.bundle)), a.mirror_dir):
            if not os.path.isdir(d):
                errs.append('folder not found (disk not mounted?): ' + d)
        if not errs:
            free = shutil.disk_usage(os.path.dirname(self.out)).free / 1e9
            if free < 10:
                errs.append('free space %.1f GB, need 10 GB' % free)
        for f in ('catalog.duckdb', 'enrich.duckdb', 'series-keys.csv'):
            if not os.path.exists(os.path.join(self.base, f)):
                errs.append('base folder lacks ' + f)
        if os.path.exists(a.bundle) and os.listdir(a.bundle):
            errs.append('bundle folder exists and is not empty: ' + a.bundle)
        if not os.path.exists(self.py):
            errs.append('python not found: ' + self.py)
        else:
            r = subprocess.run([self.py, '-I', '-c', 'import duckdb, python_calamine, requests, tqdm, fastapi, mcp'],
                               capture_output=True, text=True)
            if r.returncode:
                errs.append('python lacks a module: ' + r.stderr.strip().splitlines()[-1])
        for f in (BASE_CATALOG, FIELDS, QUESTIONS):
            if not os.path.exists(f):
                errs.append('file not found: ' + f)
        return errs

    def exec(self, n, cmd, logf):
        t = time.time()
        self.log('  $', ' '.join(cmd))
        with open(logf, 'a') as lf:
            lf.write('$ ' + ' '.join(cmd) + '\n'); lf.flush()
            rc = subprocess.run(cmd, stdout=lf, stderr=subprocess.STDOUT, cwd=ROOT).returncode
        return rc, time.time() - t

    def counts(self, n):
        import duckdb
        c = {}
        try:
            if n == 5:
                k = duckdb.connect(os.path.join(self.out, 'catalog.duckdb'), read_only=True)
                c['files'] = k.execute("select count(*) from resources where status='ok'").fetchone()[0]
                c['tables'] = k.execute('select count(*) from tables').fetchone()[0]
            if n == 6:
                k = duckdb.connect(os.path.join(self.out, 'enrich.duckdb'), read_only=True)
                c['tier_A'] = k.execute("select count(*) from table_class where tier='A'").fetchone()[0]
                c['series'] = k.execute('select count(*) from series').fetchone()[0]
            if n == 7:
                k = duckdb.connect(os.path.join(self.out, 'keys.duckdb'), read_only=True)
                c['key_columns'] = k.execute('select count(*) from key_columns').fetchone()[0]
            if n == 9:
                g = json.load(open(os.path.join(self.out, 'ground-truth.json')))
                c['questions'] = g['questions']; c['questions_changed'] = len(g['changed']); c['changed_ids'] = g['changed']
            if n == 11:
                b = json.load(open(os.path.join(self.a.bundle, 'bundle.json')))
                c['bundle_bytes'] = b['bytes']
        except Exception as e:
            c['counts_error'] = repr(e)[:200]
        return c

    def save(self):
        json.dump(self.state, open(self.statepath, 'w'), indent=1, default=str)

    def run(self):
        a = self.a
        if os.path.exists(self.out) and a.from_step <= 1:
            self.log('stop: --out exists: ' + self.out); return 2
        if not a.dry_run and a.from_step > 1 and not os.path.isdir(self.out):
            self.log('stop: --from-step needs the --out folder of the failed run'); return 2
        if a.dry_run:
            self.log('dry run: no command runs; preflight is skipped')
        for n in range(a.from_step, 12):
            if n == 2 and not a.fetch or n == 3 and not a.mirror:
                self.log('step %d %s: skipped (option not set)' % (n, NAMES[n])); continue
            self.log('step %d %s' % (n, NAMES[n]))
            if a.dry_run:
                if n == 1: self.log('  checks: disks, 10 GB free, base files, python modules')
                elif n == 4: self.log('  copy %s -> %s without %s' % (self.base, self.out, ', '.join(SKIP_COPY)))
                for c in self.commands(n): self.log('  $', ' '.join(c))
                continue
            t0 = time.time(); rec = {'command': [], 'exit': 0}
            if n == 1:
                errs = self.preflight()
                if errs:
                    for e in errs: self.log('  preflight: ' + e)
                    return 3
                os.makedirs(self.out)
            elif n == 4:
                shutil.copytree(self.base, self.out, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*SKIP_COPY))
                rec['command'] = ['copytree', self.base, self.out]
            else:
                logf = os.path.join(self.out, '%02d-%s.log' % (n, NAMES[n]))
                cmds = self.commands(n)
                for i, cmd in enumerate(cmds):
                    rec['command'].append(cmd)
                    rc, secs = self.exec(n, cmd, logf)
                    rec['exit'] = rc
                    if n == 3 and i == 0 and rc == 0:
                        todo, sel = count_to_fetch(self.catalog, a.mirror_dir)
                        rec['to_fetch'] = todo; rec['selected'] = sel
                        self.log('  mirror dry run: %d files selected, %d to fetch, cap %d' % (sel, todo, a.max_requests))
                        if todo > a.max_requests:
                            rec['exit'] = 4; rc = 4
                            self.log('  stop: more files to fetch than --max-requests')
                    if rc:
                        break
            rec['seconds'] = round(time.time() - t0, 1)
            if rec['exit'] == 0 or n == 9 and rec['exit'] == 1:
                rec.update(self.counts(n))   # exit 1 of step 9 only means that questions changed
                rec['exit'] = 0
            self.state['steps'][str(n)] = rec
            self.save()
            self.log('  exit %s, %.1f s' % (rec['exit'], rec['seconds']))
            if rec['exit']:
                self.log('stop: step %d failed; see the log in %s. Restart with --from-step %d' % (n, self.out, n))
                return rec['exit']
        if not a.dry_run:
            self.log('done: ' + self.statepath)
        return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--base', required=True, help='parsed folder to start from')
    ap.add_argument('--out', required=True, help='new parsed folder (must not exist)')
    ap.add_argument('--bundle', required=True, help='new bundle folder')
    ap.add_argument('--fetch', action='store_true')
    ap.add_argument('--mirror', action='store_true')
    ap.add_argument('--max-requests', type=int, default=300)
    ap.add_argument('--from-step', type=int, default=1)
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--debug', action='store_true')
    ap.add_argument('--python', default=sys.executable)
    ap.add_argument('--mirror-dir', default=MIRROR)
    ap.add_argument('--core-assets', default=CORE_ASSETS)
    ap.add_argument('--institutii', default=INSTITUTII)
    a = ap.parse_args(argv)
    return Run(a).run()


if __name__ == '__main__':
    sys.exit(main())
