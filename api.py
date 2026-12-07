"""P10d: read-only HTTP API and MCP endpoint over the output of parse-tables.py.

Usage (needs fastapi, duckdb, mcp, uvicorn; the first round binds to 127.0.0.1 only):
  python3 api.py --parsed DIR --catalog data/data.gov.ro/datasets.jsonl [--port 8010] [--debug]

--parsed holds catalog.duckdb and tables/ (parse-tables.py output). Parquet paths in the catalog are relative to it.
The API writes nothing and sends no network requests. Docs: /docs. MCP: POST /mcp (streamable HTTP, stateless).

SQL safety: POST /sql and the row endpoints run on a separate DuckDB connection. It holds one view per table.
After the views exist, the script sets allowed_directories=[tables/], enable_external_access=false, then
lock_configuration=true. The views still read, because allowed_directories lets DuckDB read the tables/ folder.
"""
import argparse, csv, io, json, logging, math, os, re, sys, threading, time

import duckdb
import anyio
from fastapi import Body, FastAPI, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel

log = logging.getLogger('api')

PORTAL = 'https://data.gov.ro'
SQL_ROWS = 1000          # row limit of /sql and of the row endpoint
SQL_SECONDS = 10.0       # time limit; the query is interrupted
MAX_LIST = 500
MCP_WIRE_BYTES = 72 * 1024        # same bound as tempo-ins-dump public_mcp
MCP_CALLS_PER_MINUTE = 120
MCP_PARALLEL = 2
OPS = {'gt': '>', 'lt': '<'}
VIEW_RE = re.compile(r't_[0-9a-f_]+_s\d+_t\d+')
SERIES_RE = re.compile(r'(?<![A-Za-z0-9_])s_([0-9a-f]{10})(?![A-Za-z0-9_])', re.I)
SERIES_KEY = re.compile(r'[0-9a-f]{10}')
TIERS = ('A', 'B', 'C')
KINDS = ('data', 'lookup', 'text', 'layout', 'fragment')
META_COLS = ('period', 'period_source', 'table_id')
SERIES_EXAMPLE = '0000000000'    # a series key (10 hex characters, from /v1/series); the real key depends on the parsed output

# ---------------------------------------------------------------- docs (/docs page)
# The examples come from the wave-1 output (datasets active since 2025, parsed 2026-12-07).
# On another parsed output they can give 404.
SCHOOLS = '280d52b6-4c5e-489d-9b48-3dd8961f56e0'      # Rețea școlară 2025-2026, 18,022 rows
PROC = '34251237-79c6-4af0-bfdf-a8bf30eae62a'         # Achiziții publice 2024, April-June, 8,990 rows
V_SCHOOLS = 't_280d52b6_4c5e_489d_9b48_3dd8961f56e0_s0_t0'
V_PROC = 't_34251237_79c6_4af0_bfdf_a8bf30eae62a_s0_t0'


def link(path):
    return '[`%s`](%s)' % (path, path.replace(' ', '%20'))


DOCS = f'''Read-only API over the tables that the parser finds in the files of data.gov.ro.
The portal publishes files; this API gives the cell values.

## From a search to the cell values

Click the links: each one opens a live answer. The examples use two tables:
the school network 2025-2026, and the public procurement notices of April-June 2024.

**1. Find a table.** Search words in the dataset title, the sheet name or a column name.
Diacritics are optional: `scoala` finds `școală`.
- {link('/v1/tables?q=achizitii&min_confidence=0.9')}: tables about public procurement.
- {link('/v1/tables?column=cui')}: tables with a column named CUI (company tax code).
- {link('/v1/columns?q=siruta')}: columns with SIRUTA codes (localities), and their tables.
- {link('/v1/datasets?q=retea scolara')}, then {link('/v1/datasets/retea-scolara-2025-2026')}: start from a dataset.

**2. Describe the table.** Column names and types, the header text in the file, the confidence,
the issues that the parser found, and the SQL view name. A table id is `<resource id>/<sheet>/<table>`.
- {link(f'/v1/tables/{SCHOOLS}/0/0')}
- {link(f'/v1/resources/{SCHOOLS}')}: the file, its real format, and all its tables.

**3. Read rows.** Filter with `column=value`, `column__gt=`, `column__lt=` or `column__contains=`.
Sort with `_sort=column` or `_sort=-column`. Page with `_limit` (1000 or less) and `_offset`.
- Rural schools in Cluj county: {link(f'/v1/tables/{SCHOOLS}/0/0/rows?judet_pj=CJ&mediu_loc_unitate=RURAL&_limit=5')}
- The largest procedures in Cluj: {link(f'/v1/tables/{PROC}/0/0/rows?judet=Cluj&valoare_estimata_procedura__gt=1000000&_sort=-valoare_estimata_procedura&_limit=5')}
- Schools whose name contains "Eminescu": {link(f'/v1/tables/{SCHOOLS}/0/0/rows?denumire_lunga_unitate__contains=eminescu&_limit=5')}
- The same answer as CSV: add `&_format=csv`, for example {link(f'/v1/tables/{SCHOOLS}/0/0/rows?judet_pj=CJ&_limit=20&_format=csv')}.

**4. Query with SQL.** Open **POST /v1/sql** below, click *Try it out*, and pick an example.
The query is one read-only `SELECT` over the table views and the series views. Limits: 1,000 rows and 10 seconds.

**5. Series, kinds and tiers.** Many files are the same table for another month or year.
A *series* joins them, one file for each period; a renamed or added column is tolerated.
- {link('/v1/series?q=somaj')}: series about unemployment. Then `/v1/series/<id>` (files, periods, columns) and `/v1/series/<id>/rows?period__gt=2024-02&_sort=period`.
- Each table has a `kind` (`data`, `lookup` for code lists, `text`, `layout`, `fragment`) and a `tier`: A (good), B (check the file), C (catalog only).
  Filter with `/v1/tables?tier=A,B&kind=data`.
- The id of a series is a key of 10 hex characters. It stays the same when a new period file joins the series.
- The SQL view of a series is `s_<key>`. It exists after the first call that uses the series (the first call takes longer, except for a series with 30 or more files: enrich writes it to one Parquet file).

**6. Use it from an AI assistant.** The MCP endpoint `/mcp` (streamable HTTP) has four tools:
`search_tables`, `describe_table`, `query_rows` and `run_sql`.

## Source and confidence

Each data answer has a `source` block: the dataset and file URLs on data.gov.ro, the licence,
the parse date, the parser version and the table confidence. Cite the source when you use the data.
The confidence (0 to 1) tells how sure the parser is about the header row and the table edges.
Under 0.7, compare the table with the source file.
'''

TAGS = [{'name': '1. Find', 'description': 'Search datasets, tables and columns.'},
        {'name': '2. Describe', 'description': 'Metadata of a dataset, a file (resource) or a table.'},
        {'name': '3. Data', 'description': 'Rows of one table, or SQL over all tables.'},
        {'name': 'Service', 'description': 'Status of the API.'}]


def ex(**kw):
    """openapi_examples from name=(summary, value)."""
    return {k: {'summary': s, 'value': v} for k, (s, v) in kw.items()}


EX_RID = ex(schools=('School network 2025-2026', SCHOOLS), procurement=('Public procurement, April-June 2024', PROC))
EX_SQL = ex(
    schools_by_county=('School units by county, with the rural ones', {'sql':
        f"select judet_pj, count(*) as units, count(*) filter (where mediu_loc_unitate = 'RURAL') as rural\n"
        f"from {V_SCHOOLS}\ngroup by judet_pj order by units desc"}),
    top_buyers=('Top 10 buyers by estimated value (RON), with their CUI', {'sql':
        f"select autoritate_contractanta, cui, count(*) as procedures, sum(valoare_estimata_procedura) as value_ron\n"
        f"from {V_PROC}\nwhere moneda = 'RON'\ngroup by 1, 2 order by value_ron desc limit 10"}),
    procedure_types=('Procedures by type and state', {'sql':
        f"select tip_procedura, stare_procedura, count(*) as n\nfrom {V_PROC}\ngroup by 1, 2 order by n desc"}),
    columns=('Columns and types of a view', {'sql': f"select column_name, column_type from (describe {V_SCHOOLS})"}))


class ApiError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def view_name(table_id):
    rid, sheet, tab = table_id.split('/')
    return 't_%s_s%s_t%s' % (rid.replace('-', '_'), sheet, tab)


def qid(name):
    return '"%s"' % name.replace('"', '""')


def clean(v):
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


def dicts(cur):
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


class Api:
    def __init__(self, parsed, catalog, debug=False):
        t0 = time.time()
        self.parsed = os.path.abspath(parsed)
        self.tables_dir = os.path.join(self.parsed, 'tables')
        self.main = duckdb.connect(':memory:')
        self.main.execute("attach '%s' as cat (read_only)" % os.path.join(self.parsed, 'catalog.duckdb').replace("'", "''"))
        self._load_datasets(catalog)
        self._attach_enrich()
        self.sql = duckdb.connect(':memory:')
        self.n_views = self._make_views()
        self._lock_sql()
        self.calls = []
        self.call_lock = threading.Lock()
        self.parallel = threading.Semaphore(MCP_PARALLEL)
        self.view_lock = threading.Lock()
        self.total_cache = {}          # view name -> True when the view has the column `_total` (parser v3)
        self.series_cols = {}          # series id -> [(name, type)] of its SQL view, once the view exists
        self.startup = time.time() - t0
        log.info('ready in %.2f s: %d views', self.startup, self.n_views)

    # ---------------------------------------------------------------- startup
    def _load_datasets(self, path):
        m = self.main
        m.execute('create table ds(id varchar, name varchar, title varchar, org_name varchar, org_title varchar, '
                  'license_title varchar, notes varchar, metadata_modified varchar)')
        m.execute('create table dres(id varchar, dataset_id varchar, name varchar, url varchar, format varchar, description varchar)')
        d, r = [], []
        with open(path) as fh:
            for line in fh:
                p = json.loads(line)
                o = p.get('organization') or {}
                d.append([p['id'], p.get('name'), p.get('title'), o.get('name'), o.get('title'),
                          p.get('license_title'), p.get('notes'), p.get('metadata_modified')])
                for x in p.get('resources', []):
                    r.append([x['id'], p['id'], x.get('name'), x.get('url') or x.get('datagovro_download_url'),
                              x.get('format'), (x.get('description') or '')[:500]])
        for table, rows in (('ds', d), ('dres', r)):      # one insert of column lists: executemany is slow
            m.execute('insert into %s select %s' % (table, ', '.join('unnest(?::varchar[])' for _ in rows[0])),
                      [list(c) for c in zip(*rows)])

    def _attach_enrich(self):
        """Attaches enrich.duckdb (kinds, tiers, series) read only. Without the file, an empty in-memory copy keeps the queries the same."""
        path = os.path.join(self.parsed, 'enrich.duckdb')
        self.enriched = os.path.isfile(path)
        if self.enriched:
            self.main.execute("attach '%s' as en (read_only)" % path.replace("'", "''"))
            return
        self.main.execute("attach ':memory:' as en")
        for ddl in ('create table en.table_class(table_id varchar, kind varchar, tier varchar, reasons varchar[], translation_of varchar, language varchar)',
                    'create table en.series(series_id varchar, organization varchar, org_title varchar, title varchar, signature varchar, column_names varchar[], '
                    'members integer, first_period varchar, last_period varchar, view varchar, weak_members integer, dup_periods integer, '
                    'cols_added integer, cols_removed integer, cols_renamed integer, drift_examples varchar[], '
                    'dup_content integer, repeated integer, materialized boolean)',
                    'create table en.series_members(series_id varchar, table_id varchar, period varchar, period_source varchar, issues varchar[], has_total boolean, '
                    'duplicate_of varchar, content_hash varchar)',
                    'create table en.series_columns(series_id varchar, canonical varchar, table_id varchar, source_name varchar, score double)'):
            self.main.execute(ddl)

    def _make_views(self):
        n = 0
        for tid, path in self.main.execute('select table_id, parquet_path from cat.tables').fetchall():
            full = os.path.realpath(os.path.join(self.parsed, path))
            if not full.startswith(os.path.realpath(self.tables_dir) + os.sep) or not os.path.isfile(full):
                log.warning('skip table %s: parquet missing or outside tables/', tid)
                continue
            self.sql.execute('create view %s as select * from read_parquet(\'%s\')' % (view_name(tid), full.replace("'", "''")))
            n += 1
        return n

    def _lock_sql(self):
        c = self.sql
        c.execute("set memory_limit='1GB'")
        c.execute('set threads=2')
        allowed = [os.path.realpath(self.tables_dir), os.path.join(os.path.realpath(self.parsed), 'series')]     # series/: the materialized series (P12a2)
        c.execute("set allowed_directories=[%s]" % ', '.join("'%s'" % a.replace("'", "''") for a in allowed))
        c.execute('set enable_external_access=false')
        c.execute('set lock_configuration=true')
        # Prove that the views still read after the lock; one view is enough.
        first = c.execute("select table_name from information_schema.tables limit 1").fetchall()
        if first:
            c.execute('select count(*) from %s' % first[0][0]).fetchall()

    # ---------------------------------------------------------------- helpers
    def run(self, sql, params=(), limit=None):
        """Runs a statement on the sandbox connection with a time limit; returns (names, rows, truncated)."""
        cur = self.sql.cursor()
        timer = threading.Timer(SQL_SECONDS, cur.interrupt)
        timer.start()
        try:
            cur.execute(sql, list(params))
            names = [d[0] for d in cur.description]
            rows = cur.fetchmany(limit + 1) if limit else cur.fetchall()
        except duckdb.InterruptException:
            raise ApiError(408, 'query stopped at the time limit of %g s' % SQL_SECONDS)
        except duckdb.Error as e:
            raise ApiError(400, str(e).split('\n')[0])
        finally:
            timer.cancel()
            cur.close()
        trunc = bool(limit and len(rows) > limit)
        return names, [[clean(v) for v in r] for r in (rows[:limit] if limit else rows)], trunc

    def cat(self, sql, params=()):
        cur = self.main.cursor()
        try:
            return dicts(cur.execute(sql, list(params)))
        finally:
            cur.close()

    BASE = ("select t.table_id, t.resource_id, t.sheet_index, t.sheet_name, t.table_index, t.data_rows, t.columns, t.confidence, "
            "t.issues, t.reasons, t.notes, r.package_id, r.parser_version, r.parsed_at, r.real_format, r.status, "
            "d.name as ds_name, d.title as ds_title, d.license_title, d.org_name, d.org_title, x.url as res_url, "
            "tc.kind, tc.tier, tc.translation_of, tc.language, tc.reasons as class_reasons, sm.series_id "
            "from cat.tables t join cat.resources r on r.resource_id=t.resource_id "
            "left join ds d on d.id=r.package_id left join dres x on x.id=t.resource_id "
            "left join en.table_class tc on tc.table_id=t.table_id left join en.series_members sm on sm.table_id=t.table_id")

    @staticmethod
    def source(t):
        return {'dataset_url': '%s/dataset/%s' % (PORTAL, t['ds_name']) if t.get('ds_name') else None,
                'resource_url': t.get('res_url'), 'licence': t.get('license_title'),
                'parsed_at': t.get('parsed_at'), 'parser_version': t.get('parser_version'),
                'confidence': t.get('confidence')}

    def table_item(self, t):
        return {'table_id': t['table_id'], 'resource_id': t['resource_id'], 'sheet_index': t['sheet_index'],
                'sheet_name': t['sheet_name'], 'table_index': t['table_index'], 'rows': t['data_rows'], 'columns': t['columns'],
                'confidence': t['confidence'], 'dataset': t['ds_title'], 'dataset_name': t['ds_name'],
                'organization': t['org_title'], 'organization_name': t['org_name'], 'view': view_name(t['table_id']), 'source': self.source(t),
                'kind': t['kind'], 'tier': t['tier'], 'series_id': t['series_id'], 'translation_of': t['translation_of']}

    @staticmethod
    def page(limit, offset):
        if not 1 <= limit <= MAX_LIST or offset < 0:
            raise ApiError(400, 'limit must be 1..%d and offset 0 or more' % MAX_LIST)

    def table_row(self, table_id):
        r = self.cat(self.BASE + ' where t.table_id=?', [table_id])
        if not r:
            raise ApiError(404, 'unknown table %s' % table_id)
        return r[0]

    # ---------------------------------------------------------------- operations
    def health(self):
        c = self.cat("select (select count(distinct package_id) from cat.resources r where exists(select 1 from cat.tables t where t.resource_id=r.resource_id)) as datasets, "
                     "(select count(*) from cat.resources) as resources, (select count(*) from cat.resources where status='ok') as resources_ok, "
                     "(select count(*) from cat.tables) as tables, (select max(parsed_at) from cat.resources) as parsed_at, "
                     "(select max(parser_version) from cat.resources) as parser_version")[0]
        c['views'] = self.n_views
        c['enriched'] = self.enriched
        c['series'] = self.cat('select count(*) as n from en.series')[0]['n']
        return c

    def datasets(self, q=None, org=None, limit=50, offset=0):
        self.page(limit, offset)
        w, p = [], []
        if q:
            w.append("(contains(strip_accents(lower(coalesce(d.title,''))), strip_accents(lower(?))) or contains(strip_accents(lower(coalesce(d.name,''))), strip_accents(lower(?))))")
            p += [q, q]
        if org:
            w.append("(d.org_name = ? or contains(strip_accents(lower(coalesce(d.org_title,''))), strip_accents(lower(?))))")
            p += [org, org]
        base = ("from ds d join (select r.package_id, count(*) as tables, count(distinct t.resource_id) as resources from cat.tables t "
                "join cat.resources r on r.resource_id=t.resource_id group by 1) g on g.package_id=d.id" + (' where ' + ' and '.join(w) if w else ''))
        total = self.cat('select count(*) as n ' + base, p)[0]['n']
        first, fp = '', []
        if q:       # a title match ranks before a name-only match
            first = "case when contains(strip_accents(lower(coalesce(d.title,''))), strip_accents(lower(?))) then 0 else 1 end, "
            fp = [q]
        rows = self.cat('select d.name, d.title, d.org_name, d.org_title, d.license_title, g.tables, g.resources, d.metadata_modified ' + base +
                        ' order by ' + first + 'd.title, d.name limit ? offset ?', p + fp + [limit, offset])
        for r in rows:
            r['dataset_url'] = '%s/dataset/%s' % (PORTAL, r['name'])
        return {'total': total, 'limit': limit, 'offset': offset, 'items': rows}

    def dataset(self, name):
        d = self.cat('select * from ds where name=?', [name])
        if not d:
            raise ApiError(404, 'unknown dataset %s' % name)
        d = d[0]
        res = self.cat('select x.id, x.name, x.url, x.format, x.description, r.status, r.real_format, r.parsed_at from dres x '
                       'left join cat.resources r on r.resource_id=x.id where x.dataset_id=? order by x.name', [d['id']])
        tabs = {}
        for t in self.cat(self.BASE + ' where r.package_id=? order by t.table_id', [d['id']]):
            tabs.setdefault(t['resource_id'], []).append(self.table_item(t))
        for r in res:
            r['tables'] = tabs.get(r['id'], [])
        return {'name': d['name'], 'title': d['title'], 'organization': d['org_title'], 'organization_name': d['org_name'], 'notes': d['notes'],
                'metadata_modified': d['metadata_modified'],
                'source': {'dataset_url': '%s/dataset/%s' % (PORTAL, d['name']), 'licence': d['license_title']},
                'resources': res}

    def resource(self, rid):
        r = self.cat('select r.*, x.name, x.url, x.format, d.name as ds_name, d.title as ds_title, d.license_title from cat.resources r '
                     'left join dres x on x.id=r.resource_id left join ds d on d.id=r.package_id where r.resource_id=?', [rid])
        if not r:
            raise ApiError(404, 'unknown or unparsed resource %s' % rid)
        r = r[0]
        tabs = [self.table_item(t) for t in self.cat(self.BASE + ' where t.resource_id=? order by t.sheet_index, t.table_index', [rid])]
        return {'resource_id': rid, 'name': r['name'], 'status': r['status'], 'error': r['error'], 'declared_format': r['declared_format'],
                'real_format': r['real_format'], 'bytes': r['bytes'], 'dataset': r['ds_title'], 'dataset_name': r['ds_name'], 'tables': tabs,
                'source': {'dataset_url': '%s/dataset/%s' % (PORTAL, r['ds_name']) if r['ds_name'] else None, 'resource_url': r['url'],
                           'licence': r['license_title'], 'parsed_at': r['parsed_at'], 'parser_version': r['parser_version']}}

    def tables(self, q=None, org=None, column=None, min_confidence=None, limit=50, offset=0, tier=None, kind=None):
        self.page(limit, offset)
        w, p = [], []
        for field, value, allowed in (('tier', tier, TIERS), ('kind', kind, KINDS)):
            if value:
                vals = [v.strip() for v in value.split(',') if v.strip()]
                if not vals or any(v not in allowed for v in vals):
                    raise ApiError(400, '%s must be one or more of %s, separated by commas' % (field, ', '.join(allowed)))
                w.append('tc.%s in (%s)' % (field, ','.join('?' * len(vals))))
                p += vals
        if q:
            w.append("(contains(strip_accents(lower(coalesce(d.title,''))), strip_accents(lower(?))) or contains(strip_accents(lower(coalesce(t.sheet_name,''))), strip_accents(lower(?))) or exists("
                     "select 1 from cat.columns c where c.table_id=t.table_id and (contains(strip_accents(lower(c.name)), strip_accents(lower(?))) or contains(strip_accents(lower(c.source_text)), strip_accents(lower(?))))))")
            p += [q, q, q, q]
        if org:
            w.append("(d.org_name = ? or contains(strip_accents(lower(coalesce(d.org_title,''))), strip_accents(lower(?))))")
            p += [org, org]
        if column:
            w.append("exists(select 1 from cat.columns c where c.table_id=t.table_id and (strip_accents(lower(c.name))=strip_accents(lower(?)) or strip_accents(lower(c.source_text))=strip_accents(lower(?))))")
            p += [column, column]
        if min_confidence is not None:
            w.append('t.confidence >= ?')
            p.append(min_confidence)
        where = ' where ' + ' and '.join(w) if w else ''
        total = self.cat('select count(*) as n from (' + self.BASE + where + ')', p)[0]['n']
        first, fp = '', []
        if q:       # a title match ranks before a sheet or column match
            first = "case when contains(strip_accents(lower(coalesce(d.title,''))), strip_accents(lower(?))) then 0 else 1 end, "
            fp = [q]
        rows = self.cat(self.BASE + where + ' order by ' + first + 't.confidence desc, t.table_id limit ? offset ?', p + fp + [limit, offset])
        items = [self.table_item(t) for t in rows]
        names = {}
        if items:       # the first 8 column names of each item, in one query
            ids = [i['table_id'] for i in items]
            for c in self.cat('select table_id, name from cat.columns where position <= 8 and table_id in (%s) order by table_id, position' % ','.join('?' * len(ids)), ids):
                names.setdefault(c['table_id'], []).append(c['name'])
        for i in items:
            i['column_names'] = names.get(i['table_id'], [])
        return {'total': total, 'limit': limit, 'offset': offset, 'items': items}

    def organizations(self):
        rows = self.cat('select d.org_name as slug, max(d.org_title) as title, count(distinct d.id) as datasets, count(*) as tables '
                        'from cat.tables t join cat.resources r on r.resource_id=t.resource_id join ds d on d.id=r.package_id '
                        'where d.org_name is not null group by 1 order by tables desc, title')
        return {'total': len(rows), 'items': rows}

    def column_values(self, table_id, name, q=None, limit=50):
        self.table_row(table_id)
        c = self.cat('select type from cat.columns where table_id=? and name=?', [table_id, name])
        out = self._values(view_name(table_id), c[0]['type'] if c else None, name, q, limit)
        out['table_id'] = table_id
        return out

    def _values(self, view, typ, name, q, limit):
        if typ is None:
            raise ApiError(404, 'unknown column %s' % name)
        if not 1 <= limit <= 200:
            raise ApiError(400, 'limit must be 1..200')
        col = qid(name)
        num = typ in ('BIGINT', 'DOUBLE')
        st = self.run('select count(*), count(%s), count(distinct %s)%s from %s' % (col, col, ', min(%s), max(%s)' % (col, col) if num else '', view))[1][0]
        w, p = '%s is not null' % col, []
        if q:
            w += ' and contains(strip_accents(lower(cast(%s as varchar))), strip_accents(lower(?)))' % col
            p.append(q)
        vals = self.run('select %s as value, count(*) as n from %s where %s group by 1 order by n desc, 1 limit ?' % (col, view, w), p + [limit])[1]
        out = {'column': name, 'type': typ, 'rows': st[0], 'non_null': st[1], 'distinct': st[2],
               'values': [{'value': v, 'count': n} for v, n in vals]}
        if num:
            out['min'], out['max'] = st[3], st[4]
        return out

    def columns(self, q=None, limit=100, offset=0):
        self.page(limit, offset)
        w, p = '', []
        if q:
            w = ' where contains(strip_accents(lower(c.name)), strip_accents(lower(?))) or contains(strip_accents(lower(c.source_text)), strip_accents(lower(?)))'
            p = [q, q]
        total = self.cat('select count(*) as n from cat.columns c' + w, p)[0]['n']
        rows = self.cat('select c.table_id, c.position, c.source_text, c.name, c.type, c.empty_share, d.title as dataset, d.name as dataset_name '
                        'from cat.columns c join cat.tables t on t.table_id=c.table_id join cat.resources r on r.resource_id=t.resource_id '
                        'left join ds d on d.id=r.package_id' + w + ' order by c.name, c.table_id, c.position limit ? offset ?', p + [limit, offset])
        return {'total': total, 'limit': limit, 'offset': offset, 'items': rows}

    def table(self, table_id):
        t = self.table_row(table_id)
        cols = self.cat('select position, source_text, name, type, empty_share from cat.columns where table_id=? order by position', [table_id])
        out = self.table_item(t)
        out.update({'issues': t['issues'], 'reasons': t['reasons'], 'notes': t['notes'], 'column_list': cols,
                    'tier_reasons': t['class_reasons'], 'language': t['language'], 'series': None})
        if self.has_total(view_name(table_id)):        # a system column: in the rows, not in `columns`
            cols.append({'position': None, 'source_text': 'rând de total (marcat de parser)', 'name': '_total', 'type': 'BOOLEAN', 'empty_share': None, 'system': True})
        if t['series_id'] is not None:
            sr = self.cat('select series_id, title, members, first_period, last_period, view from en.series where series_id=?', [t['series_id']])
            out['series'] = sr[0] if sr else None
        return out

    def has_total(self, view):
        """True when the view has the boolean column `_total` (parser v3 marks totals rows there; the catalog does not list it)."""
        if view not in self.total_cache:
            self.total_cache[view] = bool(self.run("select 1 from information_schema.columns where table_name = ? and column_name = '_total'", [view])[1])
        return self.total_cache[view]

    def rows(self, table_id, params, sort=None, limit=100, offset=0, columns=None, totals='include'):
        """params: list of (key, value) filter pairs; key is col, col__gt, col__lt or col__contains.
        columns: names to return (all if None); an unknown name gives 400. totals: include, exclude or only (the rows marked `_total`)."""
        t = self.table_row(table_id)
        cols = {c['name']: c['type'] for c in self.cat('select name, type from cat.columns where table_id=?', [table_id])}
        out = self._rows(view_name(table_id), cols, params, sort, limit, offset, columns, totals)
        out.update({'table_id': table_id, 'source': self.source(t)})
        return out

    def _rows(self, view, cols, params, sort, limit, offset, columns, totals='include'):
        if not 1 <= limit <= SQL_ROWS or offset < 0:
            raise ApiError(400, '_limit must be 1..%d and _offset 0 or more' % SQL_ROWS)
        if totals not in ('include', 'exclude', 'only'):
            raise ApiError(400, '_totals must be include, exclude or only')
        w, p = [], []
        if self.has_total(view):
            cols = dict(cols, _total='BOOLEAN')         # the last column of the answer
            if totals != 'include':
                w.append('coalesce("_total", false)' if totals == 'only' else 'not coalesce("_total", false)')
        elif totals == 'only':
            w.append('false')                           # no marked rows in this file
        for key, val in params:
            col, op = key, 'eq'
            if col not in cols and '__' in key:
                col, op = key.rsplit('__', 1)
            if col not in cols or op not in ('eq', 'gt', 'lt', 'contains'):
                raise ApiError(400, 'unknown column or filter: %s' % key)
            if op == 'contains':
                w.append('contains(strip_accents(lower(cast(%s as varchar))), strip_accents(lower(?)))' % qid(col))
                p.append(val)
                continue
            try:
                v = {'BIGINT': int, 'DOUBLE': float}.get(cols[col], str)(val)
                if cols[col] == 'BOOLEAN':
                    v = {'true': True, 'false': False}[val.lower()]
            except (ValueError, KeyError):
                raise ApiError(400, 'bad value %r for %s column %s' % (val, cols[col], col))
            w.append('%s %s ?' % (qid(col), OPS.get(op, '=')))
            p.append(v)
        select = '*'
        if columns:
            bad = [c for c in columns if c not in cols]
            if bad:
                raise ApiError(400, 'unknown column in _columns: %s' % bad[0])
            select = ', '.join(qid(c) for c in columns)
        order = ''
        if sort:
            parts = []
            for s_ in sort.split(','):
                col = s_.lstrip('-')
                if col not in cols:
                    raise ApiError(400, 'unknown sort column: %s' % col)
                parts.append(qid(col) + (' desc' if s_.startswith('-') else ''))
            order = ' order by ' + ', '.join(parts)
        where = ' where ' + ' and '.join(w) if w else ''
        total = self.run('select count(*) from %s%s' % (view, where), p)[1][0][0]
        names, rows, _ = self.run('select %s from %s%s%s limit ? offset ?' % (select, view, where, order), p + [limit, offset])
        return {'total': total, 'limit': limit, 'offset': offset, 'columns': names, 'rows': rows}

    # ---------------------------------------------------------------- series
    def series_row(self, sid):
        r = self.cat('select * from en.series where series_id=?', [sid]) if SERIES_KEY.fullmatch(sid or '') else None
        if not r:
            raise ApiError(404, 'unknown series %s' % sid)
        return r[0]

    @staticmethod
    def series_item(r):
        return {'series_id': r['series_id'], 'title': r['title'], 'organization': r['org_title'], 'organization_name': r['organization'],
                'members': r['members'], 'first_period': r['first_period'], 'last_period': r['last_period'], 'columns': len(r['column_names']),
                'view': r['view'], 'weak_period_members': r['weak_members'], 'duplicate_period_members': r['dup_periods'],
                'duplicate_content_members': r['dup_content'], 'repeated_content_members': r['repeated']}

    def series_list(self, q=None, org=None, limit=50, offset=0):
        self.page(limit, offset)
        w, p = [], []
        if q:
            w.append("(contains(strip_accents(lower(s.title)), strip_accents(lower(?))) or contains(strip_accents(lower(s.signature)), strip_accents(lower(?))))")
            p += [q, q]
        if org:
            w.append("(s.organization = ? or contains(strip_accents(lower(coalesce(s.org_title,''))), strip_accents(lower(?))))")
            p += [org, org]
        where = ' where ' + ' and '.join(w) if w else ''
        total = self.cat('select count(*) as n from en.series s' + where, p)[0]['n']
        rows = self.cat('select * from en.series s' + where + ' order by s.members desc, s.series_id limit ? offset ?', p + [limit, offset])
        return {'total': total, 'limit': limit, 'offset': offset, 'items': [self.series_item(r) for r in rows]}

    def series_members(self, sid):
        return self.cat('select m.table_id, m.period, m.period_source, m.issues, m.duplicate_of, t.data_rows as rows, t.confidence, t.sheet_name, '
                        'x.name as resource_name, d.title as dataset, d.name as dataset_name '
                        'from en.series_members m join cat.tables t on t.table_id=m.table_id join cat.resources r on r.resource_id=t.resource_id '
                        'left join dres x on x.id=t.resource_id left join ds d on d.id=r.package_id '
                        'where m.series_id=? order by m.period nulls last, m.table_id', [sid])

    def series_source(self, sid, members=None):
        members = members if members is not None else self.series_members(sid)
        urls = []
        for m in members:
            if m['dataset_name'] and m['dataset_name'] not in urls:
                urls.append(m['dataset_name'])
        lic = self.cat('select distinct d.license_title as l from en.series_members m join cat.tables t on t.table_id=m.table_id '
                       'join cat.resources r on r.resource_id=t.resource_id join ds d on d.id=r.package_id where m.series_id=?', [sid])
        return {'dataset_urls': ['%s/dataset/%s' % (PORTAL, n) for n in urls[:50]], 'datasets': len(urls),
                'licences': sorted(x['l'] for x in lic if x['l']), 'members': len(members)}

    def series(self, sid):
        r = self.series_row(sid)
        _, cols = self.series_view(sid)
        mem = self.series_members(sid)
        out = self.series_item(r)
        out.update({'signature': r['signature'], 'columns_added': r['cols_added'], 'columns_removed': r['cols_removed'],
                    'columns_renamed': r['cols_renamed'], 'drift_examples': r['drift_examples'],
                    'column_list': [{'position': i, 'name': n, 'type': t, **({'system': True} if n == '_total' else {})} for i, (n, t) in enumerate(cols, 1)],
                    'members_list': mem, 'source': self.series_source(sid, mem)})
        return out

    @staticmethod
    def unify_types(types):
        t = set(types)
        if len(t) == 1:
            return t.pop()
        if t == {'BIGINT', 'DOUBLE'}:
            return 'DOUBLE'
        if t == {'DATE', 'TIMESTAMP'}:
            return 'TIMESTAMP'
        return 'VARCHAR'

    def series_view(self, sid):
        """Creates the view s_<id> on first use (under a lock). Returns (view name, [(column, type)]) of the view.
        Each member is one SELECT over its Parquet file: its columns get the canonical names (a column that the member lacks is NULL;
        a column whose type differs between members gets the widest type, else text); the SELECTs are joined by UNION ALL BY NAME."""
        name = 's_%s' % sid
        if sid in self.series_cols:
            return name, self.series_cols[sid]
        with self.view_lock:
            if sid in self.series_cols:
                return name, self.series_cols[sid]
            s = self.series_row(sid)
            mat = os.path.join(self.parsed, 'series', name + '.parquet')
            if s['materialized'] and os.path.isfile(mat):      # enrich-catalog.py wrote the whole series to one file (30 or more members)
                cur = self.sql.cursor()
                try:
                    cur.execute("create or replace view %s as select * from read_parquet('%s')" % (name, mat.replace("'", "''")))
                    cols = [(r[0], r[1]) for r in cur.execute('describe %s' % name).fetchall()]
                except duckdb.Error as e:
                    raise ApiError(500, 'cannot read the series file: %s' % str(e).split('\n')[0])
                finally:
                    cur.close()
                self.total_cache[name] = any(c[0] == '_total' for c in cols)
                self.series_cols[sid] = cols
                return name, cols
            mem = self.cat('select m.table_id, m.period, m.period_source, m.has_total, t.parquet_path from en.series_members m join cat.tables t on t.table_id=m.table_id '
                           'where m.series_id=? and m.duplicate_of is null order by m.period nulls last, m.table_id', [sid])
            src = {}
            for c in self.cat('select canonical, table_id, source_name from en.series_columns where series_id=?', [sid]):
                src.setdefault(c['table_id'], {})[c['canonical']] = c['source_name']
            types = {}
            for c in self.cat('select table_id, name, type from cat.columns where table_id in (select table_id from en.series_members where series_id=? and duplicate_of is null)', [sid]):
                types[(c['table_id'], c['name'])] = c['type']
            canon = []
            for c in self.cat('select distinct canonical from en.series_columns where series_id=?', [sid]):
                canon.append(c['canonical'])
            order = {n: i for i, n in enumerate(s['column_names'])}
            canon.sort(key=lambda n: order.get(n, 10 ** 6))
            resolved = {}
            for c in canon:
                ts = [types[(m['table_id'], src[m['table_id']][c])] for m in mem if src.get(m['table_id'], {}).get(c)]
                resolved[c] = self.unify_types(ts) if ts else 'VARCHAR'
            alias = lambda c: c + '_data' if c in META_COLS else c
            any_total = any(m['has_total'] for m in mem)
            parts = []
            for m in mem:
                full = os.path.realpath(os.path.join(self.parsed, m['parquet_path']))
                if not full.startswith(os.path.realpath(self.tables_dir) + os.sep) or not os.path.isfile(full):
                    log.warning('series %s: skip member %s, parquet missing or outside tables/', sid, m['table_id'])
                    continue
                lit = lambda v: "'%s'" % str(v).replace("'", "''")
                sel = ["%s as period" % (lit(m['period']) if m['period'] else 'cast(null as varchar)'),
                       "%s as period_source" % lit(m['period_source'] or ''), "%s as table_id" % lit(m['table_id'])]
                for c in canon:
                    sname = src.get(m['table_id'], {}).get(c)
                    if sname is None:
                        sel.append('cast(null as %s) as %s' % (resolved[c], qid(alias(c))))
                    elif types[(m['table_id'], sname)] == resolved[c]:
                        sel.append('%s as %s' % (qid(sname), qid(alias(c))))
                    else:
                        sel.append('cast(%s as %s) as %s' % (qid(sname), resolved[c], qid(alias(c))))
                if any_total:
                    sel.append('"_total"' if m['has_total'] else 'false as "_total"')
                parts.append("select %s from read_parquet('%s')" % (', '.join(sel), full.replace("'", "''")))
            if not parts:
                raise ApiError(404, 'series %s has no readable member' % sid)
            cur = self.sql.cursor()
            try:
                t0 = time.time()
                cur.execute('create or replace view %s as %s' % (name, ' union all by name '.join(parts)))
                log.info('view %s: %d members, %d columns in %.2f s', name, len(parts), len(canon), time.time() - t0)
            except duckdb.Error as e:
                raise ApiError(500, 'cannot build the series view: %s' % str(e).split('\n')[0])
            finally:
                cur.close()
            cols = [('period', 'VARCHAR'), ('period_source', 'VARCHAR'), ('table_id', 'VARCHAR')] + [(alias(c), resolved[c]) for c in canon]
            if any_total:
                cols.append(('_total', 'BOOLEAN'))
            self.total_cache[name] = any_total
            self.series_cols[sid] = cols
        return name, cols

    def series_rows(self, sid, params, sort=None, limit=100, offset=0, columns=None, totals='include'):
        s = self.series_row(sid)
        view, cols = self.series_view(sid)
        out = self._rows(view, dict(cols), params, sort, limit, offset, columns, totals)
        out.update({'series_id': sid, 'title': s['title'], 'source': self.series_source(sid)})
        return out

    def series_values(self, sid, name, q=None, limit=50):
        view, cols = self.series_view(sid)
        out = self._values(view, dict(cols).get(name), name, q, limit)
        out['series_id'] = sid
        return out

    def run_sql(self, sql):
        sql = (sql or '').strip().rstrip(';')
        try:
            stmts = self.sql.extract_statements(sql)
        except duckdb.Error as e:
            raise ApiError(400, str(e).split('\n')[0])
        if len(stmts) != 1:
            raise ApiError(400, 'send exactly one statement')
        if stmts[0].type != duckdb.StatementType.SELECT:
            raise ApiError(400, 'only SELECT or WITH ... SELECT is allowed')
        sids = sorted({x.lower() for x in SERIES_RE.findall(sql)})
        for sid in sids:                   # the view of a series exists after its first use
            if self.cat('select 1 as x from en.series where series_id=?', [sid]):
                self.series_view(sid)
        names, rows, trunc = self.run(sql, (), SQL_ROWS)
        tids = []
        for v in sorted(set(VIEW_RE.findall(sql))):
            m = re.fullmatch(r't_(.+)_s(\d+)_t(\d+)', v)
            tids.append('%s/%s/%s' % (m.group(1).replace('_', '-'), m.group(2), m.group(3)))
        src = []
        for tid in tids:
            r = self.cat(self.BASE + ' where t.table_id=?', [tid])
            if r:
                src.append(dict(self.source(r[0]), table_id=tid))
        for sid in sids:
            if sid in self.series_cols:
                src.append(dict(self.series_source(sid), series_id=sid))
        return {'columns': names, 'rows': rows, 'row_limit': SQL_ROWS, 'truncated': trunc, 'source': src}


# ---------------------------------------------------------------- MCP
def fit(result, limit=MCP_WIRE_BYTES - 1024):
    """Halves the rows of a result until the JSON fits the wire bound."""
    result = jsonable_encoder(result)
    while len(json.dumps(result, ensure_ascii=False)) > limit and result.get('rows'):
        result['rows'] = result['rows'][:len(result['rows']) // 2]
        result['truncated'] = True
    return result


def build_mcp(api, allowed_hosts):
    from mcp.server.fastmcp import FastMCP
    from mcp.server.transport_security import TransportSecuritySettings
    hosts = ['127.0.0.1:*', 'localhost:*', '[::1]:*'] + list(allowed_hosts)
    fm = FastMCP('data-gov-ro-tables', stateless_http=True, json_response=True,
                 instructions='Read-only tables parsed from data.gov.ro files. Start with search_tables, then describe_table, '
                              'then query_rows or run_sql. Every answer has a source block: quote the licence and the dataset URL.',
                 transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts,
                                                              allowed_origins=['http://127.0.0.1:*', 'http://localhost:*']))

    async def call(fn, *a, **k):
        now = time.time()
        with api.call_lock:
            api.calls[:] = [c for c in api.calls if now - c < 60]
            if len(api.calls) >= MCP_CALLS_PER_MINUTE:
                return {'error': 'rate limit: %d calls per minute' % MCP_CALLS_PER_MINUTE}
            api.calls.append(now)

        def work():
            with api.parallel:
                return fn(*a, **k)
        try:
            return fit(await anyio.to_thread.run_sync(work))
        except ApiError as e:
            return {'error': e.message, 'status': e.status}

    @fm.tool()
    async def search_tables(q: str = '', column: str = '', org: str = '', min_confidence: float = 0.0, limit: int = 20):
        """Find tables by dataset title, sheet name or column name; optional exact column name, organization and confidence."""
        return await call(api.tables, q or None, org or None, column or None, min_confidence or None, min(limit, 50), 0)

    @fm.tool()
    async def describe_table(table_id: str):
        """Columns, types, confidence, issues, notes and the SQL view name of one table. table_id is resource_id/sheet/table."""
        return await call(api.table, table_id)

    @fm.tool()
    async def query_rows(table_id: str, filters: dict | None = None, sort: str = '', limit: int = 50, offset: int = 0):
        """Rows of one table. filters: {"col": value, "col__gt": v, "col__lt": v, "col__contains": text}. sort: "col" or "-col"."""
        pairs = [(k, str(v)) for k, v in (filters or {}).items()]
        return await call(api.rows, table_id, pairs, sort or None, min(limit, 200), offset)

    @fm.tool()
    async def run_sql(sql: str):
        """One read-only SELECT over the table views (names in describe_table). At most 1000 rows and 10 seconds."""
        return await call(api.run_sql, sql)
    return fm


# ---------------------------------------------------------------- app
EXPLORER_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'explorer')
API_PREFIXES = ('/v1', '/docs', '/redoc', '/openapi.json', '/mcp')
EXPLORER_HEADERS = [
    (b'content-security-policy', b"default-src 'self'; img-src 'self' data:; script-src 'self'; style-src 'self'; connect-src 'self'; "
                                 b"frame-ancestors 'none'; base-uri 'none'; form-action 'self'"),
    (b'x-content-type-options', b'nosniff'), (b'referrer-policy', b'same-origin')]


class ExplorerHeaders:
    """ASGI middleware: security headers on the explorer pages only (not on the API, /docs or /mcp)."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or scope['path'].startswith(API_PREFIXES):
            return await self.app(scope, receive, send)

        async def wrapped(msg):
            if msg['type'] == 'http.response.start':
                msg = dict(msg, headers=list(msg.get('headers', [])) + EXPLORER_HEADERS)
            await send(msg)
        await self.app(scope, receive, wrapped)


class SqlBody(BaseModel):
    sql: str


def create_app(parsed, catalog, allowed_hosts=(), debug=False):
    import contextlib
    api = Api(parsed, catalog, debug)
    fm = build_mcp(api, allowed_hosts)
    sub = fm.streamable_http_app()          # creates fm.session_manager

    @contextlib.asynccontextmanager
    async def lifespan(app):
        async with fm.session_manager.run():
            yield

    app = FastAPI(title='data.gov.ro tables API', version='0.1', lifespan=lifespan, description=DOCS, openapi_tags=TAGS)
    app.state.api = api

    @app.exception_handler(ApiError)
    async def on_error(request, e):
        return JSONResponse({'error': e.message}, status_code=e.status)

    def tid(rid, sheet, table):
        return '%s/%d/%d' % (rid, sheet, table)

    RID = Path(description='Resource id (one file on data.gov.ro).', openapi_examples=EX_RID)
    SHEET = Path(description='Sheet index in the file, from 0. A CSV file has sheet 0.', openapi_examples=ex(first=('First sheet', 0)))
    TABLE = Path(description='Table index in the sheet, from 0.', openapi_examples=ex(first=('First table', 0)))

    @app.get('/v1/health', tags=['Service'], summary='Counts and parse date')
    def health():
        return api.health()

    @app.get('/v1/datasets', tags=['1. Find'], summary='Search datasets that have tables')
    def datasets(q: str = Query(None, description='Words in the dataset title or name.',
                                openapi_examples=ex(schools=('School network', 'retea scolara'), procurement=('Public procurement', 'achizitii'),
                                                    unemployment=('Unemployment', 'somaj'))),
                 org: str = Query(None, description='Organization slug, or a part of its name.',
                                  openapi_examples=ex(none=('Any organization', ''), finance=('Ministry of Finance', 'finantelor'))),
                 limit: int = 50, offset: int = 0):
        return api.datasets(q or None, org or None, limit, offset)

    @app.get('/v1/datasets/{name}', tags=['2. Describe'], summary='One dataset: metadata, files and their tables')
    def dataset(name: str = Path(description='Dataset name (the slug in the data.gov.ro URL).',
                                 openapi_examples=ex(schools=('School network 2025-2026', 'retea-scolara-2025-2026'),
                                                     procurement=('Public procurement 2024', 'achizitii-publice-2024')))):
        return api.dataset(name)

    @app.get('/v1/resources/{rid}', tags=['2. Describe'], summary='One file: status, real format and tables')
    def resource(rid: str = RID):
        return api.resource(rid)

    @app.get('/v1/tables', tags=['1. Find'], summary='Search tables by title, sheet or column')
    def tables(q: str = Query(None, description='Words in the dataset title, the sheet name or a column name.',
                              openapi_examples=ex(procurement=('Public procurement', 'achizitii'), budget=('Budget', 'buget'),
                                                  unemployment=('Unemployment', 'somaj'))),
               org: str = Query(None, description='Organization slug, or a part of its name.'),
               column: str = Query(None, description='Exact column name (SQL name or header text in the file).',
                                   openapi_examples=ex(none=('Any column', ''), cui=('CUI (company tax code)', 'cui'),
                                                       siruta=('SIRUTA (locality code)', 'cod_siruta_unitate'))),
               min_confidence: float = Query(None, ge=0, le=1, description='Keep tables at this confidence or more.',
                                             openapi_examples=ex(good=('Good tables only (clear the field for all)', 0.9))),
               tier: str = Query(None, description='Quality tier: A (good), B (check the file), C (catalog only). A comma list is allowed: `A,B`.',
                                 openapi_examples=ex(none=('Any tier', ''), a=('Tier A only', 'A'), ab=('Tiers A and B', 'A,B'))),
               kind: str = Query(None, description='Kind of table: data, lookup (code list), text, layout or fragment. A comma list is allowed.',
                                 openapi_examples=ex(none=('Any kind', ''), data=('Data tables', 'data'), lookup=('Code lists', 'lookup'))),
               limit: int = 50, offset: int = 0):
        return api.tables(q or None, org or None, column or None, min_confidence, limit, offset, tier or None, kind or None)

    @app.get('/v1/tables/{rid}/{sheet}/{table}', tags=['2. Describe'], summary='One table: columns, confidence, issues, SQL view name')
    def table(rid: str = RID, sheet: int = SHEET, table: int = TABLE):
        return api.table(tid(rid, sheet, table))

    @app.get('/v1/organizations', tags=['1. Find'], summary='Organizations that have tables, with counts')
    def organizations():
        """The slug of an organization goes into the `org` parameter of `/v1/datasets` and `/v1/tables`.
        The list has the organizations with the most tables first. Example: `/v1/organizations`."""
        return api.organizations()

    @app.get('/v1/tables/{rid}/{sheet}/{table}/columns/{name}/values', tags=['2. Describe'],
             summary='Values of one column: top values with counts, distinct count, min and max')
    def column_values(rid: str = RID, sheet: int = SHEET, table: int = TABLE,
                      name: str = Path(description='SQL name of the column, from the table description.',
                                       openapi_examples=ex(county=('Schools: county', 'judet_pj'))),
                      q: str = Query(None, description='Keep the values that contain these letters (diacritics and case are ignored).',
                                     openapi_examples=ex(none=('All values', ''), cj=('Values with "cj"', 'cj'))),
                      limit: int = Query(50, description='Values to return, 200 or less.',
                                         openapi_examples=ex(five=('Five values', 5), thirty=('Up to 30 values', 30)))):
        """The most frequent values of the column, with their counts. `distinct` counts all distinct values of the column.
        A number column also gives `min` and `max`. Example:
        `/v1/tables/280d52b6-4c5e-489d-9b48-3dd8961f56e0/0/0/columns/judet_pj/values?limit=5`."""
        return api.column_values(tid(rid, sheet, table), name, q or None, limit)

    @app.get('/v1/tables/{rid}/{sheet}/{table}/rows', tags=['3. Data'], summary='Rows of one table, with filters, sort and paging')
    def rows(request: Request, rid: str = RID, sheet: int = SHEET, table: int = TABLE,
             sort: str = Query(None, alias='_sort', description='A column name; a leading "-" sorts high to low.',
                               openapi_examples=ex(none=('Source order', ''), value=('Procurement: largest value first', '-valoare_estimata_procedura'),
                                                   name=('Schools: by name', 'denumire_lunga_unitate'))),
             limit: int = Query(100, alias='_limit', description='Rows per page, 1000 or less.'),
             offset: int = Query(0, alias='_offset'),
             fmt: str = Query('json', alias='_format', pattern='^(json|csv)$'),
             totals: str = Query('include', alias='_totals', pattern='^(include|exclude|only)$',
                                 description='Rows that the parser marked as totals (the column `_total`): `include` (default), `exclude` or `only`.'),
             columns: str = Query(None, alias='_columns', description='Comma-separated column names to return. Default: all columns.',
                                  openapi_examples=ex(none=('All columns', ''), some=('Schools: three columns', 'judet_pj,denumire_lunga_unitate,mediu_loc_unitate')))):
        """Filters are extra query parameters, so the form below cannot show them. Type them in the URL:
        `column=value`, `column__gt=v`, `column__lt=v`, `column__contains=text`. `_columns=a,b,c` returns only these columns (a table can have thousands). Example:
        `/v1/tables/34251237-79c6-4af0-bfdf-a8bf30eae62a/0/0/rows?judet=Cluj&valoare_estimata_procedura__gt=1000000&_sort=-valoare_estimata_procedura`.
        The column names are in the table description."""
        sort = sort or None
        pairs = [(k, v) for k, v in request.query_params.multi_items() if not k.startswith('_')]
        out = api.rows(tid(rid, sheet, table), pairs, sort, limit, offset, [c for c in columns.split(',') if c] if columns else None, totals)
        if fmt == 'json':
            return out
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(out['columns'])
        w.writerows(out['rows'])
        s = out['source']
        return Response(buf.getvalue(), media_type='text/csv; charset=utf-8',
                        headers={'X-Source-Dataset': s['dataset_url'] or '', 'X-Source-Resource': s['resource_url'] or '',
                                 'X-Licence': s['licence'] or '', 'X-Parsed-At': s['parsed_at'] or '',
                                 'X-Parser-Version': str(s['parser_version']), 'X-Confidence': str(s['confidence']),
                                 'X-Total-Rows': str(out['total'])})


    SID = Path(description='Series id, from the series search. A series is one table over many files: one file for each month, quarter or year.',
               openapi_examples=ex(first=('ANOFM, Șomajul înregistrat', SERIES_EXAMPLE)))

    @app.get('/v1/series', tags=['1. Find'], summary='Search series: the same table published again for each period')
    def series_list(q: str = Query(None, description='Words in the series title or in a column name.',
                                   openapi_examples=ex(unemployment=('Unemployment', 'somaj'), payments=('Payments', 'plati'))),
                    org: str = Query(None, description='Organization slug, or a part of its name.'),
                    limit: int = 50, offset: int = 0):
        """A series joins the files of one organization that have the same columns (a renamed or added column is tolerated), one file for each period.
        The series with the most files come first. Example: `/v1/series?q=somaj`."""
        return api.series_list(q or None, org or None, limit, offset)

    @app.get('/v1/series/{sid}', tags=['2. Describe'], summary='One series: members with periods, columns, SQL view name')
    def series(sid: str = SID):
        """`members_list` has one row for each file, with its period and where the period came from (`period_source`:
        `resource_name`, `dataset_title`, `sheet_name`, `file_name` or `created`; `created` is a weak guess). The issue `duplicate_period`
        marks two members with the same period. `duplicate_of` names the older member with the same period and the same rows: the series leaves it out.
        The issue `repeated_content` marks a member with the same rows as an older period. The view `s_<id>` has the columns `period`, `period_source`, `table_id` and the data columns.
        A column that two members type differently has the widest type, else text. Example: `/v1/series/<id>`, with the id from `/v1/series`."""
        return api.series(sid)

    @app.get('/v1/series/{sid}/columns/{name}/values', tags=['2. Describe'], summary='Values of one column over the whole series')
    def series_values(sid: str = SID, name: str = Path(description='Column name, from the series description.', openapi_examples=ex(period=('Period', 'period'))),
                      q: str = Query(None, description='Keep the values that contain these letters.'),
                      limit: int = Query(50, description='Values to return, 200 or less.')):
        return api.series_values(sid, name, q or None, limit)

    @app.get('/v1/series/{sid}/rows', tags=['3. Data'], summary='Rows of a series, with filters, sort and paging')
    def series_rows(request: Request, sid: str = SID,
                    sort: str = Query(None, alias='_sort', description='A column name; a leading "-" sorts high to low.',
                                      openapi_examples=ex(none=('Source order', ''), period=('Latest period first', '-period'))),
                    limit: int = Query(100, alias='_limit', description='Rows per page, 1000 or less.'),
                    offset: int = Query(0, alias='_offset'),
                    fmt: str = Query('json', alias='_format', pattern='^(json|csv)$'),
                    totals: str = Query('include', alias='_totals', pattern='^(include|exclude|only)$',
                                        description='Rows that the parser marked as totals (the column `_total`): `include` (default), `exclude` or `only`.'),
                    columns: str = Query(None, alias='_columns', description='Comma-separated column names to return. Default: all columns.')):
        """The same filters as the rows of one table: `column=value`, `column__gt=v`, `column__lt=v`, `column__contains=text`.
        The column `period` takes a range: `period__gt=2024-02&period__lt=2024-07` (both bounds are exclusive; periods are text like
        `2024-03`, `2024-Q2`, `2024-S1` or `2024`). Example: `/v1/series/<id>/rows?period__gt=2024-02&_sort=period`."""
        sort = sort or None
        pairs = [(k, v) for k, v in request.query_params.multi_items() if not k.startswith('_')]
        out = api.series_rows(sid, pairs, sort, limit, offset, [c for c in columns.split(',') if c] if columns else None, totals)
        if fmt == 'json':
            return out
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(out['columns'])
        w.writerows(out['rows'])
        return Response(buf.getvalue(), media_type='text/csv; charset=utf-8', headers={'X-Total-Rows': str(out['total']), 'X-Series-Id': str(sid)})

    @app.get('/v1/columns', tags=['1. Find'], summary='Search columns across all tables')
    def columns(q: str = Query(None, description='A part of the column name or of the header text in the file.',
                               openapi_examples=ex(siruta=('SIRUTA codes', 'siruta'), cui=('CUI codes', 'cui'), county=('County', 'judet'))),
                limit: int = 100, offset: int = 0):
        return api.columns(q or None, limit, offset)

    @app.post('/v1/sql', tags=['3. Data'], summary='Read-only SQL over the table views')
    def sql(body: SqlBody = Body(openapi_examples=EX_SQL)):
        """One `SELECT` (or `WITH`) statement over the table views. A view name is `t_<resource id>_s<sheet>_t<table>`,
        with `_` for `-`; the table description gives it. Limits: 1,000 rows and 10 seconds.
        The SQL cannot read files, attach databases or change settings."""
        return api.run_sql(body.sql)

    for r in sub.routes:                    # the /mcp route; its lifespan is run above
        app.router.routes.append(r)
    if os.path.isdir(EXPLORER_DIR):         # last, so that it does not hide a route
        app.add_middleware(ExplorerHeaders)
        app.mount('/', StaticFiles(directory=EXPLORER_DIR, html=True), name='explorer')
    return app


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--parsed', required=True)
    ap.add_argument('--catalog', required=True)
    ap.add_argument('--port', type=int, default=8010)
    ap.add_argument('--debug', action='store_true')
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.debug else logging.INFO, format='%(asctime)s %(message)s')
    import uvicorn
    uvicorn.run(create_app(a.parsed, a.catalog, debug=a.debug), host='127.0.0.1', port=a.port,
                log_level='debug' if a.debug else 'info')


if __name__ == '__main__':
    main()
