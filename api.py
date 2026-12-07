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
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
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
        self.sql = duckdb.connect(':memory:')
        self.n_views = self._make_views()
        self._lock_sql()
        self.calls = []
        self.call_lock = threading.Lock()
        self.parallel = threading.Semaphore(MCP_PARALLEL)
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
        c.execute("set allowed_directories=['%s']" % os.path.realpath(self.tables_dir).replace("'", "''"))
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
            "d.name as ds_name, d.title as ds_title, d.license_title, d.org_name, d.org_title, x.url as res_url "
            "from cat.tables t join cat.resources r on r.resource_id=t.resource_id "
            "left join ds d on d.id=r.package_id left join dres x on x.id=t.resource_id")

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
                'organization': t['org_title'], 'view': view_name(t['table_id']), 'source': self.source(t)}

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
        return c

    def datasets(self, q=None, org=None, limit=50, offset=0):
        self.page(limit, offset)
        w, p = [], []
        if q:
            w.append("(contains(lower(coalesce(d.title,'')), lower(?)) or contains(lower(coalesce(d.name,'')), lower(?)))")
            p += [q, q]
        if org:
            w.append("(d.org_name = ? or contains(lower(coalesce(d.org_title,'')), lower(?)))")
            p += [org, org]
        base = ("from ds d join (select r.package_id, count(*) as tables, count(distinct t.resource_id) as resources from cat.tables t "
                "join cat.resources r on r.resource_id=t.resource_id group by 1) g on g.package_id=d.id" + (' where ' + ' and '.join(w) if w else ''))
        total = self.cat('select count(*) as n ' + base, p)[0]['n']
        rows = self.cat('select d.name, d.title, d.org_name, d.org_title, d.license_title, g.tables, g.resources, d.metadata_modified ' + base +
                        ' order by d.title, d.name limit ? offset ?', p + [limit, offset])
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
        return {'name': d['name'], 'title': d['title'], 'organization': d['org_title'], 'notes': d['notes'],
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

    def tables(self, q=None, org=None, column=None, min_confidence=None, limit=50, offset=0):
        self.page(limit, offset)
        w, p = [], []
        if q:
            w.append("(contains(lower(coalesce(d.title,'')), lower(?)) or contains(lower(coalesce(t.sheet_name,'')), lower(?)) or exists("
                     "select 1 from cat.columns c where c.table_id=t.table_id and (contains(lower(c.name), lower(?)) or contains(lower(c.source_text), lower(?)))))")
            p += [q, q, q, q]
        if org:
            w.append("(d.org_name = ? or contains(lower(coalesce(d.org_title,'')), lower(?)))")
            p += [org, org]
        if column:
            w.append("exists(select 1 from cat.columns c where c.table_id=t.table_id and (lower(c.name)=lower(?) or lower(c.source_text)=lower(?)))")
            p += [column, column]
        if min_confidence is not None:
            w.append('t.confidence >= ?')
            p.append(min_confidence)
        where = ' where ' + ' and '.join(w) if w else ''
        total = self.cat('select count(*) as n from (' + self.BASE + where + ')', p)[0]['n']
        rows = self.cat(self.BASE + where + ' order by t.confidence desc, t.table_id limit ? offset ?', p + [limit, offset])
        return {'total': total, 'limit': limit, 'offset': offset, 'items': [self.table_item(t) for t in rows]}

    def columns(self, q=None, limit=100, offset=0):
        self.page(limit, offset)
        w, p = '', []
        if q:
            w = ' where contains(lower(c.name), lower(?)) or contains(lower(c.source_text), lower(?))'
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
        out.update({'issues': t['issues'], 'reasons': t['reasons'], 'notes': t['notes'], 'column_list': cols})
        return out

    def rows(self, table_id, params, sort=None, limit=100, offset=0):
        """params: list of (key, value) filter pairs; key is col, col__gt, col__lt or col__contains."""
        t = self.table_row(table_id)
        cols = {c['name']: c['type'] for c in self.cat('select name, type from cat.columns where table_id=?', [table_id])}
        if not 1 <= limit <= SQL_ROWS or offset < 0:
            raise ApiError(400, '_limit must be 1..%d and _offset 0 or more' % SQL_ROWS)
        w, p = [], []
        for key, val in params:
            col, op = key, 'eq'
            if col not in cols and '__' in key:
                col, op = key.rsplit('__', 1)
            if col not in cols or op not in ('eq', 'gt', 'lt', 'contains'):
                raise ApiError(400, 'unknown column or filter: %s' % key)
            if op == 'contains':
                w.append('contains(lower(cast(%s as varchar)), lower(?))' % qid(col))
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
        order = ''
        if sort:
            parts = []
            for s in sort.split(','):
                col = s.lstrip('-')
                if col not in cols:
                    raise ApiError(400, 'unknown sort column: %s' % col)
                parts.append(qid(col) + (' desc' if s.startswith('-') else ''))
            order = ' order by ' + ', '.join(parts)
        view = view_name(table_id)
        where = ' where ' + ' and '.join(w) if w else ''
        total = self.run('select count(*) from %s%s' % (view, where), p)[1][0][0]
        names, rows, _ = self.run('select * from %s%s%s limit ? offset ?' % (view, where, order), p + [limit, offset])
        return {'table_id': table_id, 'total': total, 'limit': limit, 'offset': offset, 'columns': names, 'rows': rows, 'source': self.source(t)}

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

    app = FastAPI(title='data.gov.ro tables API', version='0.1', lifespan=lifespan,
                  description='Read-only API over tables parsed from data.gov.ro files. Every data answer has a source block.')
    app.state.api = api

    @app.exception_handler(ApiError)
    async def on_error(request, e):
        return JSONResponse({'error': e.message}, status_code=e.status)

    def tid(rid, sheet, table):
        return '%s/%d/%d' % (rid, sheet, table)

    @app.get('/v1/health')
    def health():
        return api.health()

    @app.get('/v1/datasets')
    def datasets(q: str = None, org: str = None, limit: int = 50, offset: int = 0):
        return api.datasets(q, org, limit, offset)

    @app.get('/v1/datasets/{name}')
    def dataset(name: str):
        return api.dataset(name)

    @app.get('/v1/resources/{rid}')
    def resource(rid: str):
        return api.resource(rid)

    @app.get('/v1/tables')
    def tables(q: str = None, org: str = None, column: str = None, min_confidence: float = None, limit: int = 50, offset: int = 0):
        return api.tables(q, org, column, min_confidence, limit, offset)

    @app.get('/v1/tables/{rid}/{sheet}/{table}')
    def table(rid: str, sheet: int, table: int):
        return api.table(tid(rid, sheet, table))

    @app.get('/v1/tables/{rid}/{sheet}/{table}/rows')
    def rows(request: Request, rid: str, sheet: int, table: int, sort: str = Query(None, alias='_sort'),
             limit: int = Query(100, alias='_limit'), offset: int = Query(0, alias='_offset'),
             fmt: str = Query('json', alias='_format', pattern='^(json|csv)$')):
        """Filters are query parameters: col=value, col__gt=v, col__lt=v, col__contains=text."""
        pairs = [(k, v) for k, v in request.query_params.multi_items() if not k.startswith('_')]
        out = api.rows(tid(rid, sheet, table), pairs, sort, limit, offset)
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

    @app.get('/v1/columns')
    def columns(q: str = None, limit: int = 100, offset: int = 0):
        return api.columns(q, limit, offset)

    @app.post('/v1/sql')
    def sql(body: SqlBody):
        return api.run_sql(body.sql)

    for r in sub.routes:                    # the /mcp route; its lifespan is run above
        app.router.routes.append(r)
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
