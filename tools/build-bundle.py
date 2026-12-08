"""P12c1: builds the public bundle of the parsed output (the folder that api.py serves on the VPS).

Usage: python3 tools/build-bundle.py --parsed DIR --out DIR      (needs duckdb)

The bundle holds the tier-A tables and every table that is a member of a series, of any tier.
Without the tier-B members, many series lose files and their answers change.
It has: tables/ (Parquet, same relative paths), series/ (the materialized series), a filtered catalog.duckdb
(tables, resources, columns; no datapusher), a filtered enrich.duckdb (all four tables), a filtered valhay.duckdb (P12b4, when the source has one), a filtered keys.duckdb (P10e2, when the source has one: all four tables; `cui_names` only for the tax IDs that remain) and bundle.json.
The output folder must not exist. The source folder is read only.
"""
import argparse, datetime, json, os, shutil, subprocess, sys, time

import duckdb

ENRICH_TABLES = ('table_class', 'series', 'series_members', 'series_columns')


def q(path):
    return "'%s'" % str(path).replace("'", "''")


def build(parsed, out):
    t0 = time.time()
    parsed, out = os.path.abspath(parsed), os.path.abspath(out)
    if os.path.exists(out):
        sys.exit('error: %s exists; choose a new folder (there is no --force)' % out)
    src_cat, src_en = os.path.join(parsed, 'catalog.duckdb'), os.path.join(parsed, 'enrich.duckdb')
    if not os.path.isfile(src_cat):
        sys.exit('error: %s not found' % src_cat)
    os.makedirs(out)
    con = duckdb.connect(':memory:')
    con.execute('attach %s as sc (read_only)' % q(src_cat))
    has_en = os.path.isfile(src_en)
    if has_en:
        con.execute('attach %s as se (read_only)' % q(src_en))
        con.execute("create table keep as select table_id from se.table_class where tier = 'A' "
                    "union select table_id from se.series_members")
    else:
        con.execute('create table keep as select table_id from sc.tables')      # no enrich: all tables
    rows = con.execute('select t.table_id, t.parquet_path from sc.tables t join keep k on k.table_id = t.table_id').fetchall()
    n_bytes, missing, kept = 0, [], []
    for tid, rel in rows:
        s = os.path.join(parsed, rel)
        if not os.path.isfile(s):
            missing.append(tid)
            continue
        d = os.path.join(out, rel)
        os.makedirs(os.path.dirname(d), exist_ok=True)
        shutil.copy2(s, d)
        n_bytes += os.path.getsize(d)
        kept.append(tid)
    con.execute('create table ids(table_id varchar)')
    con.execute('insert into ids select unnest(?::varchar[])', [kept])
    n_series = 0
    series_bytes = 0
    if os.path.isdir(os.path.join(parsed, 'series')):
        shutil.copytree(os.path.join(parsed, 'series'), os.path.join(out, 'series'))
        series_bytes = sum(os.path.getsize(os.path.join(out, 'series', f)) for f in os.listdir(os.path.join(out, 'series')))
    # filtered catalog: same column definitions, rows of the bundled tables only
    con.execute('attach %s as oc' % q(os.path.join(out, 'catalog.duckdb')))
    for name, flt in (('tables', 'table_id in (select table_id from ids)'),
                      ('columns', 'table_id in (select table_id from ids)'),
                      ('resources', 'resource_id in (select resource_id from sc.tables where table_id in (select table_id from ids))')):
        con.execute('create table oc.%s as select * from sc.%s where %s' % (name, name, flt))
    con.execute('detach oc')
    if has_en:
        con.execute('attach %s as oe' % q(os.path.join(out, 'enrich.duckdb')))
        for name in ENRICH_TABLES:
            if name == 'series':
                flt = 'series_id in (select series_id from se.series_members where table_id in (select table_id from ids))'
            elif name in ('series_members', 'series_columns', 'table_class'):
                flt = 'table_id in (select table_id from ids)'
            con.execute('create table oe.%s as select * from se.%s where %s' % (name, name, flt))
        n_series = con.execute('select count(*) from oe.series').fetchone()[0]
        con.execute('detach oe')
    src_vh = os.path.join(parsed, 'valhay.duckdb')
    if os.path.isfile(src_vh) and has_en:       # P12b4: the value index and the register flags, for the bundled tables and series
        con.execute('attach %s as sv (read_only)' % q(src_vh))
        con.execute('attach %s as ov' % q(os.path.join(out, 'valhay.duckdb')))
        con.execute('create table ov.vals as select * from sv.vals where table_id in (select table_id from ids)')
        con.execute('create table ov.registers as select * from sv.registers where series_id in (select series_id from se.series_members where table_id in (select table_id from ids))')
        con.execute('detach ov')
    src_ky = os.path.join(parsed, 'keys.duckdb')
    if os.path.isfile(src_ky):       # P10e2: the key columns and values of the bundled tables; the names of the tax IDs that remain; the provenance of the references
        con.execute('attach %s as sk (read_only)' % q(src_ky))
        con.execute('attach %s as ok' % q(os.path.join(out, 'keys.duckdb')))
        for name in ('key_columns', 'key_values'):
            con.execute('create table ok.%s as select * from sk.%s where table_id in (select table_id from ids)' % (name, name))
        con.execute("create table ok.cui_names as select * from sk.cui_names where cui in (select distinct try_cast(value as bigint) from ok.key_values where key = 'cui')")
        con.execute('create table ok.refs as select * from sk.refs')
        con.execute('detach ok')
    con.close()
    try:
        commit = subprocess.run(['git', '-C', os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rev-parse', '--short', 'HEAD'],
                                capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        commit = None
    info = {'source': parsed, 'built_at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
            'tables': len(kept), 'series': n_series, 'missing_parquet': len(missing),
            'bytes_tables': n_bytes, 'bytes_series': series_bytes, 'bytes': n_bytes + series_bytes, 'git_commit': commit,
            'seconds': round(time.time() - t0, 1)}
    with open(os.path.join(out, 'bundle.json'), 'w') as fh:
        json.dump(info, fh, indent=2)
        fh.write('\n')
    return info


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--parsed', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    print(json.dumps(build(a.parsed, a.out), indent=2))


if __name__ == '__main__':
    main()
