"""P12b4: builds `valhay.duckdb` in the parsed folder: the cell values of small text columns, for the search of api.py, and the register flags of the series.

Usage: python3 tools/build-value-index.py --parsed DIR [--catalog data/data.gov.ro/datasets.jsonl] [--workers 4] [--no-registers]

Table `vals(table_id, vals varchar[])`: for each table of tier A or B (all tables without enrich.duckdb), the distinct values
of each text column with 100 distinct values or fewer, folded (lower case, no accents). A value without a letter, or longer than 80 characters, is left out.
Table `registers(series_id, is_register, overlap, pairs)`: a series is a register when 60% or more of the pairs of consecutive files
share 50% or more of the rows of the smaller file (the content comparison of P12b2, on the columns that have values in every file). It needs --catalog (api.py reads the series views).
The parsed folder gets one new file, valhay.duckdb (written under another name, then renamed). The rest is read only.
"""
import argparse, concurrent.futures, importlib.util, os, re, sys, time

import duckdb

MAX_DISTINCT = 100
MAX_LEN = 80
MAX_VALUES = 400            # values of one table
OVERLAP = 0.5
REGISTER_SHARE = 0.6            # a series is a register when this share of its pairs counts (3 files with 1 good pair of 2 is not one: a mix of lists)
COMMON_SHARE = 0.6              # a pair of files counts when its common columns are this share of the columns of the smaller file
DATED = re.compile(r'\d{4}-\d{2}(-\d{2})?')       # a period that is a month or a day
ROWNO = re.compile(r'(nr_?crt|nr|crt|id|nr_?curent|numar_?curent|index)')


def q(s):
    return "'%s'" % str(s).replace("'", "''")


def qi(n):
    return '"%s"' % n.replace('"', '""')


def table_values(con, path, cols):
    """The folded small-domain values of the text columns `cols` of one Parquet file."""
    src = 'read_parquet(%s)' % q(path)
    sizes = con.execute('select %s from %s' % (', '.join('approx_count_distinct(%s)' % qi(c) for c in cols), src)).fetchone()
    out = set()
    for c, n in zip(cols, sizes):
        if n == 0 or n > MAX_DISTINCT + 10:
            continue
        rows = con.execute('select distinct strip_accents(lower(trim(cast(%s as varchar)))) from %s where %s is not null limit %d' % (qi(c), src, qi(c), MAX_DISTINCT + 1)).fetchall()
        if len(rows) > MAX_DISTINCT:
            continue
        out.update(r[0] for r in rows if r[0] and len(r[0]) <= MAX_LEN and any(ch.isalpha() for ch in r[0]))
    return sorted(out)[:MAX_VALUES]


def build_vals(parsed, out, workers):
    cat = duckdb.connect(':memory:')
    cat.execute('attach %s as c (read_only)' % q(os.path.join(parsed, 'catalog.duckdb')))
    en = os.path.join(parsed, 'enrich.duckdb')
    if os.path.isfile(en):
        cat.execute('attach %s as e (read_only)' % q(en))
        rows = cat.execute("select t.table_id, t.parquet_path from c.tables t join e.table_class tc on tc.table_id = t.table_id where tc.tier in ('A', 'B')").fetchall()
    else:
        rows = cat.execute('select table_id, parquet_path from c.tables').fetchall()
    cols = {}
    for tid, name in cat.execute("select table_id, name from c.columns where type = 'VARCHAR' and name <> '_total' order by table_id, position").fetchall():
        cols.setdefault(tid, []).append(name)
    todo = [(tid, rel) for tid, rel in rows if tid in cols]
    local = __import__('threading').local()

    def work(item):
        tid, rel = item
        if not hasattr(local, 'con'):
            local.con = duckdb.connect(':memory:')
        path = os.path.join(parsed, rel)
        try:
            return tid, table_values(local.con, path, cols[tid][:200])
        except duckdb.Error as e:
            print('skip %s: %s' % (tid, str(e).split('\n')[0]), file=sys.stderr)
            return tid, []
    out.execute('create table vals(table_id varchar, vals varchar[])')
    done = n_vals = 0
    t0 = time.time()
    with concurrent.futures.ThreadPoolExecutor(workers) as ex:
        batch = []
        for tid, v in ex.map(work, todo):
            done += 1
            if v:
                batch.append((tid, v))
                n_vals += len(v)
            if len(batch) >= 500:
                out.executemany('insert into vals values (?, ?)', batch)
                batch = []
            if done % 5000 == 0:
                print('%d/%d tables, %.0f s' % (done, len(todo), time.time() - t0), file=sys.stderr)
        if batch:
            out.executemany('insert into vals values (?, ?)', batch)
    return len(todo), n_vals


def load_api():
    spec = importlib.util.spec_from_file_location('api_mod', os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'api.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def build_registers(parsed, catalog, out, only=None):
    """One row for each series of 2 files or more: the share of consecutive pairs with an overlap of OVERLAP or more."""
    mod = load_api()
    api = mod.Api(parsed, catalog, memory_limit='4GB')
    out.execute('create table registers(series_id varchar, is_register boolean, overlap double, pairs integer)')
    sids = [r['series_id'] for r in api.cat('select series_id from en.series where members >= 2 order by series_id') if not only or r['series_id'] in only]
    t0 = time.time()
    n_reg = 0
    for i, sid in enumerate(sids):
        mem = api.cat('select table_id, data_rows, period from en.series_members m join cat.tables t using (table_id) where series_id = ? and duplicate_of is null order by period nulls last, table_id', [sid])
        if len(mem) < 2:
            continue
        try:
            view, cols = api.series_view(sid)
            types = {n: t for n, t in cols}
            data_cols = [n for n, _ in cols if n not in mod.META_COLS and n != '_total' and not ROWNO.fullmatch(n)]
            k = 8 if sum(m['data_rows'] or 0 for m in mem) > 500000 else 1
            cur = api.sql.cursor()
            shares = []
            try:
                # columns with values in each file (a row-number column is left out)
                cnt = {r[0]: {n for n, c in zip(data_cols, r[1:]) if c > 0} for r in cur.execute('select table_id, %s from %s group by 1' % (', '.join('count(%s)' % mod.qid(n) for n in data_cols), view)).fetchall()} if data_cols else {}
                for a, b in zip(mem, mem[1:]):
                    ca, cb = cnt.get(a['table_id'], set()), cnt.get(b['table_id'], set())
                    common = ca & cb
                    small = min(len(ca), len(cb))
                    num = {n for n in ca | cb if types.get(n) in ('BIGINT', 'DOUBLE')}
                    # a pair counts when the common columns are COMMON_SHARE or more of the smaller file's columns and hold every numeric column of both files:
                    # value columns that change name from file to file (one for each year) make a series of values, not a list
                    # The files must be dated lists: a period of a year, a quarter or a half year names a reporting period (the same rows with new values), not a list at a date.
                    if not common or len(common) < COMMON_SHARE * small or not num <= common or not (DATED.fullmatch(a['period'] or '') and DATED.fullmatch(b['period'] or '')):
                        shares.append(0.0)
                        continue
                    names = ', '.join(mod.qid(n) for n in sorted(common))
                    x, y = [set(h for (h,) in cur.execute('select distinct hash(%s) as h from %s where table_id = ? and hash(%s) %% %d = 0' % (names, view, names, k), [t['table_id']]).fetchall()) for t in (a, b)]
                    if x and y:
                        shares.append(len(x & y) / min(len(x), len(y)))
            finally:
                cur.close()
        except (mod.ApiError, duckdb.Error) as e:
            print('skip series %s: %s' % (sid, str(e).split('\n')[0][:100]), file=sys.stderr)
            continue
        if len(shares) < 2:         # one pair is too little to call a series a register
            continue
        good = sum(s >= OVERLAP for s in shares) / len(shares)
        is_reg = good >= REGISTER_SHARE
        n_reg += is_reg
        out.execute('insert into registers values (?, ?, ?, ?)', [sid, is_reg, round(good, 3), len(shares)])
        if (i + 1) % 200 == 0:
            print('%d/%d series, %.0f s' % (i + 1, len(sids), time.time() - t0), file=sys.stderr)
    return len(sids), n_reg


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--parsed', required=True)
    ap.add_argument('--catalog', default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'data.gov.ro', 'datasets.jsonl'))
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--no-registers', action='store_true')
    ap.add_argument('--series', help='check these series only (comma separated), and write nothing but the registers table; for a trial')
    a = ap.parse_args(argv)
    parsed = os.path.abspath(a.parsed)
    final = os.path.join(parsed, 'valhay.duckdb')
    tmp = final + '.new'
    if os.path.exists(tmp):
        os.remove(tmp)
    t0 = time.time()
    out = duckdb.connect(tmp)
    if a.series:
        n_series, n_reg = build_registers(parsed, a.catalog, out, set(a.series.split(',')))
        print(out.execute('select * from registers').fetchall())
        out.close()
        os.remove(tmp)
        return
    n_tables, n_vals = build_vals(parsed, out, a.workers)
    t1 = time.time()
    print('values: %d tables read, %d values, %.1f s' % (n_tables, n_vals, t1 - t0))
    if a.no_registers or not os.path.isfile(a.catalog):
        out.execute('create table registers(series_id varchar, is_register boolean, overlap double, pairs integer)')
        print('registers: skipped (no --catalog file, or --no-registers)')
    else:
        n_series, n_reg = build_registers(parsed, a.catalog, out)
        print('registers: %d series checked, %d registers, %.1f s' % (n_series, n_reg, time.time() - t1))
    out.close()
    os.replace(tmp, final)
    print('wrote %s, %.1f MB, %.1f s in all' % (final, os.path.getsize(final) / 1e6, time.time() - t0))


if __name__ == '__main__':
    main()
