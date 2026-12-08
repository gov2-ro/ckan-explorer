"""P10e1: key columns (county, tax ID, SIRUTA) of the tables of a parse-tables.py output.

Usage (needs duckdb):
  python3 link-keys.py --parsed DIR --core-assets DIR --institutii FILE [--tiers A,B,C] [--debug]

Reads DIR/catalog.duckdb and DIR/enrich.duckdb (read only), the Parquet files, core-assets (data/geo/judete.csv,
siruta-2026.csv, siruta-2025.csv) and institutii-publice (institutii.csv, column `cif`).
Writes DIR/keys.duckdb (through a temporary name, then renamed). No other file in DIR. No network requests.
Rules: docs/specs/P10e-key-columns.md.

keys.duckdb:
  key_columns(table_id, column, key, method, resolved_share, distinct_values)   method: `name` or `values`
  key_values(table_id, column, raw, key, value)   one row for each distinct raw value that resolves. `raw` is the value
         cast to text (a number column gives `12` or `12.0`). `value` is text: county code, tax ID without RO, SIRUTA code.
  cui_names(cui, institutie_id, name, county)   from institutii.csv, for the tax IDs found in key_values
  refs(source, path, sha1, rows, read_at)   provenance of each reference file
Rows of a table with `_total` true are left out.
"""
import argparse, csv, datetime, hashlib, logging, os, re, sys, tempfile, time, unicodedata
import threading
from concurrent.futures import ThreadPoolExecutor

import duckdb

log = logging.getLogger('link-keys')

COUNTY_NAME_MIN = 0.90     # county, name method: share of resolved distinct values
COUNTY_VALUES_MIN = 0.95   # county, values method
COUNTY_VALUES_DISTINCT = 10
COUNTY_VALUES_MAX_DISTINCT = 600   # prefilter: a county column has few spellings
CUI_MIN = 0.80
SIRUTA_MIN = 0.80
CUI_KEY = (2, 3, 5, 7, 1, 2, 3, 5, 7)   # 753217532 reversed
DISTINCT_CAP = 3_000_000


def fold(s):
    s = unicodedata.normalize('NFD', (s or '').lower())
    return ''.join(ch for ch in s if unicodedata.category(ch) != 'Mn')


def norm(s):
    return re.sub(r'[^a-z0-9]+', ' ', fold(s)).strip()


# ---------------------------------------------------------------- names of key columns
NAME_PATTERNS = {
    'county': re.compile(r'(^|_)(jud|judet|judetul|county)(_|$)'),
    'cui': re.compile(r'(^|_)(cui|cif|cuicif|cui_cif|cod_?fiscal|cod_identificare_fiscala|identificare_fiscala|tax_?id|vat)(_|$)'),
    'siruta': re.compile(r'(^|_)(siruta|cod_?siruta|cod_?uat|uat_cod|cod_?localitate)(_|$)'),
}


def name_matches(key, colname):
    return bool(NAME_PATTERNS[key].search(fold(colname)))


# ---------------------------------------------------------------- reference data
def read_semicolon_csv(path):
    """Read a CSV of core-assets (BOM, `;` or `,` as separator)."""
    with open(path, encoding='utf-8-sig', newline='') as f:
        head = f.readline()
        f.seek(0)
        delim = ';' if head.count(';') > head.count(',') else ','
        return list(csv.DictReader(f, delimiter=delim))


def sha1_file(path):
    h = hashlib.sha1()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


class Refs:
    """The reference data and the resolvers of the three keys."""
    def __init__(self, geo_dir, institutii_path=None):
        self.paths = {}
        self.counties = {}     # folded text -> code
        self.jud = {}          # JUD number (int) -> code
        self.siruta = set()
        self.codes = set()
        jpath = os.path.join(geo_dir, 'judete.csv')
        self.paths['judete.csv'] = (jpath, 'core-assets')
        rows = read_semicolon_csv(jpath)
        self._row_counts = {'judete.csv': len(rows)}
        by_siruta = {}
        for r in rows:
            code = r['cod']
            self.codes.add(code)
            for k in (r['cod'], r['nume'], r['nume_ascii']):
                self.counties[norm(k)] = code
            by_siruta[str(int(r['siruta']))] = code
        self.counties['bucuresti'] = 'B'
        self.counties['municipiul bucuresti'] = 'B'
        self.counties['buc'] = 'B'
        for i, fn in enumerate(('siruta-2026.csv', 'siruta-2025.csv')):
            path = os.path.join(geo_dir, fn)
            self.paths[fn] = (path, 'core-assets')
            srows = read_semicolon_csv(path)
            self._row_counts[fn] = len(srows)
            for r in srows:
                self.siruta.add(int(r['SIRUTA']))
                if i == 0 and r['NIV'] == '1':
                    code = by_siruta.get(str(int(r['SIRUTA'])))
                    if code:
                        self.jud[int(r['JUD'])] = code
        self.institutii = {}   # cui (int) -> [(id, name, county)]
        self.institutii_path = institutii_path
        if institutii_path:
            self.paths['institutii.csv'] = (institutii_path, 'institutii-publice')
            with open(institutii_path, encoding='utf-8-sig', newline='') as f:
                n = 0
                for r in csv.DictReader(f):
                    n += 1
                    cif = (r.get('cif') or '').strip()
                    if cif.isdigit():
                        self.institutii.setdefault(int(cif), []).append((r['id'], r['name'], r.get('county') or ''))
            self._row_counts['institutii.csv'] = n

    # ---- county
    _PREFIX = {'judetul', 'jud', 'judet', 'county'}
    _BUC = re.compile(r'^(bucuresti )?sector(ul)? ?[1-6]$')

    def county(self, raw, allow_number=False):
        n = norm(raw)
        if not n:
            return None
        if allow_number and re.fullmatch(r'\d{1,2}( 0)?', n):
            return self.jud.get(int(n.split()[0]))
        toks = n.split()
        while len(toks) > 1 and toks[0] in self._PREFIX:
            toks = toks[1:]
        if len(toks) > 1 and toks[0] in ('municipiul', 'mun', 'municipiu') and toks[1] in ('bucuresti', 'buc'):
            toks = toks[1:]
        n = ' '.join(toks)
        if self._BUC.match(n):
            return 'B'
        code = self.counties.get(n)
        if code is None and re.search('[?\ufffd]', raw or ''):
            code = self._lost_letter(raw)
        return code

    def _lost_letter(self, raw):
        """A source with a lost letter (`CARA?-SEVERIN`): `?` or U+FFFD stands for one letter. The value resolves only
        when exactly one county name matches (Opus, 2026-12-08: the ANOFM file of 2026-02 misses 3,711 people of CS otherwise)."""
        f = re.sub(r'[^a-z0-9?\ufffd]+', ' ', fold(raw)).strip()
        toks = f.split()
        while len(toks) > 1 and toks[0] in self._PREFIX:
            toks = toks[1:]
        f = ' '.join(toks)
        if len(re.sub(r'[?\ufffd ]', '', f)) < 3:          # too few known letters to be sure
            return None
        rx = re.compile('^' + ''.join('[a-z]' if ch in '?\ufffd' else re.escape(ch) for ch in f) + '$')
        codes = {c for name, c in self.counties.items() if rx.match(name)}
        return codes.pop() if len(codes) == 1 else None

    # ---- tax ID
    @staticmethod
    def cui(raw):
        """Return the tax ID as an integer, or None when the control digit is wrong."""
        s = re.sub(r'\s+', '', raw or '').upper()
        if s.startswith('RO'):
            s = s[2:]
        if s.endswith('.0'):
            s = s[:-2]
        if not re.fullmatch(r'\d{2,10}', s):
            return None
        body, ctrl = s[:-1][::-1], int(s[-1])
        total = sum(int(d) * k for d, k in zip(body, CUI_KEY))
        if total * 10 % 11 % 10 != ctrl:
            return None
        return int(s)

    # ---- SIRUTA
    def siruta_code(self, raw):
        s = (raw or '').strip()
        if s.endswith('.0'):
            s = s[:-2]
        if not re.fullmatch(r'\d{1,7}', s):
            return None
        v = int(s)
        return v if v in self.siruta else None

    def resolve(self, key, raw, name_method=True):
        """Return the canonical value as text, or None."""
        if key == 'county':
            return self.county(raw, allow_number=name_method)
        if key == 'cui':
            v = self.cui(raw)
        else:
            v = self.siruta_code(raw)
        return None if v is None else str(v)


# ---------------------------------------------------------------- detection
def detect(refs, key, colname, ctype, values):
    """Test one column. `values`: its distinct values (text), totals rows already left out.
    Return (method, resolved_share, distinct_values, {raw: canonical}) or None."""
    vals = [v for v in values if v is not None and str(v).strip() != '']
    nd = len(vals)
    if nd == 0:
        return None
    by_name = name_matches(key, colname)
    if by_name:
        res = {v: c for v in vals if (c := refs.resolve(key, v, True)) is not None}
        share = len(res) / nd
        thr = {'county': COUNTY_NAME_MIN, 'cui': CUI_MIN, 'siruta': SIRUTA_MIN}[key]
        if share >= thr:
            return 'name', share, nd, res
    if key == 'county' and ctype == 'VARCHAR' and nd >= COUNTY_VALUES_DISTINCT:
        res = {v: c for v in vals if (c := refs.resolve(key, v, False)) is not None}
        share = len(res) / nd
        if share >= COUNTY_VALUES_MIN:
            return 'values', share, nd, res
    return None


TEXT_TYPES = ('VARCHAR',)
NUM_TYPES = ('BIGINT', 'DOUBLE', 'INTEGER', 'HUGEINT', 'SMALLINT', 'TINYINT', 'UBIGINT', 'UINTEGER')


def q(name):
    return '"' + name.replace('"', '""') + '"'


def scan_table(con, refs, table_id, path, debug=False):
    """Return (key_columns rows, key_values rows) of one Parquet file."""
    cols = con.execute('select * from read_parquet(?) limit 0', [path]).description
    types = {c[0]: str(c[1]).upper() for c in cols}
    has_total = '_total' in types
    where = ' where not coalesce(_total, false)' if has_total else ''
    src = "read_parquet('%s')" % path.replace("'", "''")
    cand = {}   # column -> keys to test by name
    values_cand = []
    for c, t in types.items():
        if c == '_total':
            continue
        keys = [k for k in NAME_PATTERNS if name_matches(k, c) and (t in TEXT_TYPES or t in NUM_TYPES)]
        if keys:
            cand[c] = keys
        if t in TEXT_TYPES and c not in cand:
            values_cand.append(c)
    if values_cand:
        sel = ', '.join('approx_count_distinct(%s)' % q(c) for c in values_cand)
        counts = con.execute('select %s from %s%s' % (sel, src, where)).fetchone()
        values_cand = [c for c, n in zip(values_cand, counts) if COUNTY_VALUES_DISTINCT <= n <= COUNTY_VALUES_MAX_DISTINCT]
    kc, kv = [], []
    todo = [(c, cand[c]) for c in cand] + [(c, ['county']) for c in values_cand]
    for c, keys in todo:
        t = types[c]
        rows = con.execute('select distinct cast(%s as varchar) from %s%s limit %d' % (q(c), src, where, DISTINCT_CAP)).fetchall()
        values = [r[0] for r in rows if r[0] is not None]
        for key in keys:
            hit = detect(refs, key, c, t, values)
            if debug:
                nd = len([v for v in values if v.strip()])
                log.debug('%s %s %s: %s share %s of %d', table_id, c, key, hit[0] if hit else '-',
                          '%.3f' % hit[1] if hit else '-', nd)
            if hit:
                method, share, nd, res = hit
                kc.append((table_id, c, key, method, round(share, 4), nd))
                for raw, val in res.items():
                    kv.append((table_id, c, raw, key, val))
    return kc, kv


# ---------------------------------------------------------------- run
def write_csv(path, rows):
    with open(path, 'w', newline='', encoding='utf-8') as f:
        csv.writer(f).writerows(rows)


def tables_to_scan(parsed, tiers):
    cat = duckdb.connect(os.path.join(parsed, 'catalog.duckdb'), read_only=True)
    paths = dict(cat.execute('select table_id, parquet_path from tables').fetchall())
    cat.close()
    epath = os.path.join(parsed, 'enrich.duckdb')
    if tiers is not None and os.path.exists(epath):
        en = duckdb.connect(epath, read_only=True)
        ok = {r[0] for r in en.execute('select table_id from table_class where tier in (%s)' % ','.join('?' * len(tiers)), list(tiers)).fetchall()}
        en.close()
        paths = {k: v for k, v in paths.items() if k in ok}
    return sorted((k, os.path.join(parsed, v)) for k, v in paths.items() if v and os.path.exists(os.path.join(parsed, v)))


def run(parsed, core_assets, institutii, tiers=None, debug=False, workers=4):
    t0 = time.time()
    refs = Refs(os.path.join(core_assets, 'data', 'geo') if os.path.isdir(os.path.join(core_assets, 'data', 'geo')) else core_assets,
                institutii)
    todo = tables_to_scan(parsed, tiers)
    log.info('%d tables to scan', len(todo))
    tmp = tempfile.mkdtemp(prefix='link-keys-')
    kc_path, kv_path = os.path.join(tmp, 'kc.csv'), os.path.join(tmp, 'kv.csv')
    n_kc = n_kv = 0
    tl = threading.local()

    def work_tl(item):
        local_con = getattr(tl, 'con', None)
        if local_con is None:
            tl.con = duckdb.connect()
        tid, path = item
        try:
            return scan_table(tl.con, refs, tid, path, debug)
        except Exception as e:
            log.warning('%s: %s', tid, str(e)[:200])
            return [], []

    with open(kc_path, 'w', newline='', encoding='utf-8') as fc, open(kv_path, 'w', newline='', encoding='utf-8') as fv, \
            ThreadPoolExecutor(workers) as ex:
        wc, wv = csv.writer(fc), csv.writer(fv)
        for i, (kc, kv) in enumerate(ex.map(work_tl, todo), 1):
            wc.writerows(kc)
            wv.writerows(kv)
            n_kc += len(kc)
            n_kv += len(kv)
            if i % 2000 == 0:
                log.info('%d/%d tables, %d key columns, %.0fs', i, len(todo), n_kc, time.time() - t0)

    out = os.path.join(parsed, 'keys.duckdb')
    tmp_out = out + '.tmp'
    for p in (tmp_out, tmp_out + '.wal'):
        if os.path.exists(p):
            os.remove(p)
    con = duckdb.connect(tmp_out)
    con.execute('create table key_columns(table_id varchar, "column" varchar, key varchar, method varchar, resolved_share double, distinct_values bigint)')
    con.execute('create table key_values(table_id varchar, "column" varchar, raw varchar, key varchar, value varchar)')
    con.execute('create table cui_names(cui bigint, institutie_id varchar, name varchar, county varchar)')
    con.execute('create table refs(source varchar, path varchar, sha1 varchar, rows bigint, read_at varchar)')
    con.execute("insert into key_columns select * from read_csv(?, header=false, columns={'a':'VARCHAR','b':'VARCHAR','c':'VARCHAR','d':'VARCHAR','e':'DOUBLE','f':'BIGINT'}, quote='\"', escape='\"')", [kc_path])
    con.execute("insert into key_values select * from read_csv(?, header=false, all_varchar=true, columns={'a':'VARCHAR','b':'VARCHAR','c':'VARCHAR','d':'VARCHAR','e':'VARCHAR'}, quote='\"', escape='\"')", [kv_path])
    found = {int(r[0]) for r in con.execute("select distinct value from key_values where key = 'cui'").fetchall()}
    names = [(c, i, n, cty) for c in sorted(found) for (i, n, cty) in refs.institutii.get(c, [])]
    con.executemany('insert into cui_names values (?, ?, ?, ?)', names)
    now = datetime.datetime.now().isoformat(timespec='seconds')
    for src, (path, project) in refs.paths.items():
        con.execute('insert into refs values (?, ?, ?, ?, ?)', [project + '/' + src, os.path.abspath(path), sha1_file(path), refs._row_counts[src], now])
    con.execute('checkpoint')
    con.close()
    os.replace(tmp_out, out)
    for p in (kc_path, kv_path):
        os.remove(p)
    os.rmdir(tmp)
    log.info('wrote %s: %d key columns, %d key values, %d tax-ID names, %.0fs', out, n_kc, n_kv, len(names), time.time() - t0)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--parsed', required=True)
    ap.add_argument('--core-assets', required=True)
    ap.add_argument('--institutii', required=True)
    ap.add_argument('--tiers', default='A,B,C', help='comma separated, default all')
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--debug', action='store_true')
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.debug else logging.INFO, format='%(asctime)s %(message)s')
    tiers = [t.strip().upper() for t in a.tiers.split(',') if t.strip()]
    run(a.parsed, a.core_assets, a.institutii, None if set(tiers) >= {'A', 'B', 'C'} else tiers, a.debug, a.workers)


if __name__ == '__main__':
    main()
