"""P10d: read-only HTTP API and MCP endpoint over the output of parse-tables.py.

Usage (needs fastapi, duckdb, mcp, uvicorn; the first round binds to 127.0.0.1 only):
  python3 api.py --parsed DIR --catalog data/data.gov.ro/datasets.jsonl [--port 8010] [--debug]
    [--host 127.0.0.1] [--allowed-host NAME ...] [--proxy-headers] [--rate-limit 60] [--global-rate-limit 300] [--memory-limit 1GB] [--catalog-memory-limit 512MB]

--parsed holds catalog.duckdb and tables/ (parse-tables.py output). Parquet paths in the catalog are relative to it.
The API writes nothing and sends no network requests. Docs: /docs. MCP: POST /mcp (streamable HTTP, stateless).

SQL safety: POST /sql and the row endpoints run on a separate DuckDB connection. It holds one view per table,
made on first use: a statement that names a view t_* makes it first (P12c1). The connection never lists the views that do not exist yet.
Right after startup, the script sets allowed_directories=[tables/], enable_external_access=false, then
lock_configuration=true. The views still read, because allowed_directories lets DuckDB read the tables/ folder.
"""
import argparse, collections, contextvars, csv, difflib, io, json, logging, math, os, re, sys, threading, time, unicodedata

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
MCP_ANSWER_BYTES = 20 * 1024      # one tool answer, as JSON (P12b)
CELL_CHARS = 200                  # a longer text cell is cut in an MCP answer
MCP_CALLS_PER_MINUTE = 60         # per client (P12c1)
MCP_GLOBAL_CALLS_PER_MINUTE = 300 # all clients together
SQL_WAIT_SECONDS = 5.0            # a second /sql statement waits this long for the first one, then gets 429
RATE_KEYS = 5000                  # clients in the rate table; the least recently seen is dropped
STOP_WORDS = frozenset('din the and for was were are what how many much with from care fost sunt este era erau avut pentru sau prin intre peste pana catre mai cel cea cei cele lui ale unui unei cati cate cat ceea ori daca which have has had did does each between cum primele fiecare dupa most about that this when where who than into over some any also there their its'.split())     # words that carry no topic (P12b3)
ORG_SMALL = frozenset('de din pentru si in la a al ale cu pe of the and for sau prin sub lui catre'.split())      # words of an organization name that give no initial
MATCH_GOOD = 0.6                  # `match` is good when this share of the content words of the query is in the title, the context or the organization (P12b3)
MCP_PARALLEL = 2
OPS = {'gt': '>', 'lt': '<'}
VIEW_RE = re.compile(r't_[0-9a-f_]+_s\d+_t\d+')
SERIES_RE = re.compile(r'(?<![A-Za-z0-9_])s_([0-9a-f]{10})(?![A-Za-z0-9_])', re.I)
SERIES_KEY = re.compile(r'[0-9a-f]{10}')
TIERS = ('A', 'B', 'C')
KINDS = ('data', 'lookup', 'text', 'layout', 'fragment')
META_COLS = ('period', 'period_source', 'table_id')
CONTEXT_CHARS = 300               # the `context` of a card or of describe (P12b2)
TITLE_SCORE, REST_SCORE = 2, 1             # a query word in the title part of a card counts 2, in another part 1 (times its weight)
NUMBER_WEIGHT = 0.25                # a number in a query (a count) weighs less than a word; a year or a year range (2025-2026) keeps the full weight (P12b4)
YEAR_RE = re.compile(r'(19|20)\d\d')
SERIES_VALUES = 3000               # cell values kept in the search text of one series (P12b4)
OVERLAP = 0.5                     # two files of one period "overlap" when this share of the smaller file's rows is in both (P12b2)
UNITS = [(re.compile(r'\bmii\s+(lei|ron|euro|eur)\b|\bthousand\s+(lei|ron|euro|eur)\b'), 'mii lei'), (re.compile(r'\b(mil|milioane|mln)\.?\s+(lei|ron|euro|eur)\b'), 'milioane lei'),
         (re.compile(r'\b(lei|ron)\b'), 'lei'), (re.compile(r'\b(euro|eur)\b|€'), 'euro'), (re.compile(r'%|\bprocent'), '%'),
         (re.compile(r'\bkt\b'), 'kt'), (re.compile(r'\bt\s*co2|\btone\b|\btonne'), 'tone'), (re.compile(r'\bpersoane\b'), 'persoane')]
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
A view is made when a statement first names it, so `information_schema` does not list all views: find the view names with {link('/v1/tables')}.

**5. Series, kinds and tiers.** Many files are the same table for another month or year.
A *series* joins them, one file for each period; a renamed or added column is tolerated.
- {link('/v1/series?q=somaj')}: series about unemployment. Then `/v1/series/<id>` (files, periods, columns) and `/v1/series/<id>/rows?period__gt=2024-02&_sort=period`.
- Each table has a `kind` (`data`, `lookup` for code lists, `text`, `layout`, `fragment`) and a `tier`: A (good), B (check the file), C (catalog only).
  Filter with `/v1/tables?tier=A,B&kind=data`.
- The id of a series is a key of 10 hex characters. It stays the same when a new period file joins the series.
- The SQL view of a series is `s_<key>`. It exists after the first call that uses the series (the first call takes longer, except for a series with 30 or more files: enrich writes it to one Parquet file).

**5b. Keys.** A county, a tax ID or a SIRUTA code is written in many ways. When the server has `keys.duckdb`:
{link('/v1/keys/county/CJ')} lists the tables and series that have rows for Cluj; `/v1/keys/cui/<tax ID>` lists those that name one institution.

**6. Use it from an AI assistant.** The MCP endpoint `/mcp` (streamable HTTP) has five tools:
`find_data` (series and tier-A tables; `county` and `cui` keep the cards that have the value), `describe`, `column_values`, `query` (filters, `county`, `cui`, `siruta`, period, group by, aggregates; totals rows out by default) and `run_sql`.
Each answer has a source block and a citation sentence (`lang`: `ro` or `en`). The client `tools/mcp-call.py` calls a tool from the shell.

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
    def __init__(self, status, message, retry_after=None):
        self.status, self.message, self.retry_after = status, message, retry_after


def view_name(table_id):
    rid, sheet, tab = table_id.split('/')
    return 't_%s_s%s_t%s' % (rid.replace('-', '_'), sheet, tab)


def qid(name):
    return '"%s"' % name.replace('"', '""')


def strip_text(t):
    """Lower case, no accents: the same form as the SQL `strip_accents(lower(...))`."""
    return ''.join(ch for ch in unicodedata.normalize('NFKD', (t or '').lower()) if not unicodedata.combining(ch))


def fold(v):
    """The form of a text for a comparison: lower case, no accents (ş = ș, ţ = ț), no space at the ends (P12b4). The SQL twin is `trim(strip_accents(lower(x)))`."""
    return strip_text(str(v)).strip()


PERIOD_RE = re.compile(r'(\d{4})(?:-(?:(\d{2})(?:-\d{2})?|[Qq]([1-4])|[Ss]([12])))?')


def period_months(p):
    """The months that a period text covers, as (first, last) with month index year*12+month-1: `2024` (the year), `2024-05` or `2024-05-17` (the month),
    `2024-Q2` (3 months), `2024-S1` (6 months). None for another text (P12b4)."""
    m = PERIOD_RE.fullmatch((p or '').strip())
    if not m:
        return None
    y = int(m.group(1)) * 12
    if m.group(2):
        mo = int(m.group(2))
        return (y + mo - 1, y + mo - 1) if 1 <= mo <= 12 else None
    if m.group(3):
        q = int(m.group(3))
        return y + 3 * q - 3, y + 3 * q - 1
    if m.group(4):
        h = int(m.group(4))
        return y + 6 * h - 6, y + 6 * h - 1
    return y, y + 11


def period_in(per, lo='', hi=''):
    """True when the period text `per` (of a series member) overlaps the range from `lo` to `hi` (bounds as 2024, 2024-05, 2024-Q2).
    A month matches the quarter and the year that hold it. A bound or period that is no period text compares as a text prefix, as before P12b4."""
    if not per:
        return False
    pm = period_months(per)
    lm, hm = period_months(lo) if lo else None, period_months(hi) if hi else None
    ok = True
    if lo:
        ok = ok and ((pm[1] >= lm[0]) if pm and lm else per[:len(lo)] >= lo)
    if hi:
        ok = ok and ((pm[0] <= hm[1]) if pm and hm else per[:len(hi)] <= hi)
    return ok


def org_aliases(title):
    """Short names of an organization (P12b3): the initials of its name without the small words (`Agenția Națională pentru Locuințe` -> `anl`)
    and a name in brackets (`(ADR NE)` -> `adr ne`, `adrne`). Lower case, no accents. Needs 3 initials or more."""
    out = set()
    t = strip_text(title)
    for b in re.findall(r'\(([^)]{2,30})\)', t):
        b = b.strip().strip('.')
        if re.fullmatch(r'[a-z0-9. ]{2,30}', b):
            out.add(b.replace('.', ''))
            out.add(re.sub(r'[ .]', '', b))
    words = [w for w in re.split(r'[^a-z0-9]+', re.sub(r'\([^)]*\)', ' ', t)) if w and w not in ORG_SMALL]
    ini = ''.join(w[0] for w in words if w[0].isalpha())
    if len(ini) >= 3:
        out.add(ini)
    return sorted(x for x in out if len(x) >= 3)


def query_words(query):
    """The content words of a query as (normalized word, pattern, SQL function). A word of 4 letters or fewer matches as a whole word;
    a longer word loses its last 2 letters, but keeps 5 letters or more (consulare -> consula, someri -> somer, judet -> judet).
    A stem of 4 letters matched too much (Opus, 2026-12-08: `some` found "Someș" before "șomeri"). Words of under 3 letters and stop words are left out."""
    words, seen = [], set()
    for w in re.split(r'[^\w]+', strip_text(query)):          # accents first: `România` must not split at the `â`
        if len(w) >= 3 and w not in STOP_WORDS and w not in seen:      # a word that repeats counts once (P12b4)
            seen.add(w)
            words.append((w, '(^|[^a-z0-9])%s([^a-z0-9]|$)' % re.escape(w), 'regexp_matches') if len(w) <= 4 else (w, w[:max(5, len(w) - 2)], 'contains'))
    return words


def word_in(word, text):
    """True when a query word (an item of query_words) is in a normalized text; the same rule as the SQL."""
    return bool(re.search(word[1], text)) if word[2] == 'regexp_matches' else word[1] in text


def clean(v):
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


def dicts(cur):
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


class Limiter:
    """A sliding window of calls for each client key, and an optional window for all clients. Limits are functions: they can change at run time."""
    def __init__(self, client_limit, global_limit=None, seconds=60.0, max_keys=RATE_KEYS, clock=time.monotonic):
        self.client_limit, self.global_limit, self.seconds, self.max_keys, self.clock = client_limit, global_limit, seconds, max_keys, clock
        self.clients, self.total = collections.OrderedDict(), []
        self.lock = threading.Lock()

    def clear(self):
        with self.lock:
            self.clients.clear()
            self.total.clear()

    def check(self, key):
        """Counts one call. Returns None when it is allowed, else (scope, limit, seconds to wait); scope is 'client' or 'global'."""
        now = self.clock()
        with self.lock:
            w = self.clients.get(key)
            if w is None:
                w = self.clients[key] = []
                while len(self.clients) > self.max_keys:
                    self.clients.popitem(last=False)
            else:
                self.clients.move_to_end(key)
            w[:] = [c for c in w if now - c < self.seconds]
            self.total[:] = [c for c in self.total if now - c < self.seconds]
            gl = self.global_limit() if self.global_limit else None
            if len(w) >= self.client_limit():
                return 'client', self.client_limit(), max(1, math.ceil(self.seconds - (now - w[0])))
            if gl is not None and len(self.total) >= gl:
                return 'global', gl, max(1, math.ceil(self.seconds - (now - self.total[0])))
            w.append(now)
            self.total.append(now)
        return None


CLIENT = contextvars.ContextVar('client', default='-')      # the peer address of the request (uvicorn sets it from the proxy headers)


class ClientKey:
    """ASGI middleware: puts the peer address in CLIENT. It does not read X-Forwarded-For; uvicorn does that with --proxy-headers."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http':
            CLIENT.set((scope.get('client') or ('-', 0))[0])
        await self.app(scope, receive, send)


class Api:
    def __init__(self, parsed, catalog, debug=False, rate_limit=MCP_CALLS_PER_MINUTE, global_rate_limit=MCP_GLOBAL_CALLS_PER_MINUTE, memory_limit='1GB', catalog_memory_limit='512MB'):
        t0 = time.time()
        self.rate_limit, self.global_rate_limit, self.memory_limit = rate_limit, global_rate_limit, memory_limit
        self.mcp_limiter = Limiter(lambda: self.rate_limit, lambda: self.global_rate_limit)
        self.rest_limiter = Limiter(lambda: self.rate_limit)
        self.sql_gate = threading.Semaphore(1)       # one /sql statement at a time
        self.sql_wait = SQL_WAIT_SECONDS
        self.parsed = os.path.abspath(parsed)
        self.tables_dir = os.path.join(self.parsed, 'tables')
        self.main = duckdb.connect(':memory:')
        self.main.execute("set memory_limit='%s'" % catalog_memory_limit.replace("'", ''))      # the catalog and the search texts: without a limit DuckDB may use 80% of the RAM (P12b4)
        self.main.execute("attach '%s' as cat (read_only)" % os.path.join(self.parsed, 'catalog.duckdb').replace("'", "''"))
        self._load_datasets(catalog)
        self._attach_enrich()
        self._attach_vals()
        self._attach_keys()
        self.hay_ready = False
        self.df_cache = {}             # (pattern, SQL function) of a query word -> number of cards with the word (P12b4)
        self.n_docs = None
        self.col_format = bool(self.main.execute("select 1 from duckdb_columns() where database_name='cat' and table_name='columns' and column_name='format'").fetchall())
        self._hay()
        self.sql = duckdb.connect(':memory:')
        self.n_views = self.main.execute('select count(*) from cat.tables').fetchone()[0]      # views that can exist; each is made on first use
        self.made = set()                  # names of the table views that exist
        self.table_lock = threading.Lock()
        self._lock_sql()
        self.parallel = threading.Semaphore(MCP_PARALLEL)
        self.view_lock = threading.Lock()
        self.total_cache = {}          # view name -> True when the view has the column `_total` (parser v3)
        self.dup_groups = {}           # series id -> period_groups(), once computed
        self.series_cols = {}          # series id -> [(name, type)] of its SQL view, once the view exists
        self.startup = time.time() - t0
        log.info('ready in %.2f s: %d tables (views are made on first use)', self.startup, self.n_views)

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

    def _attach_vals(self):
        """Attaches valhay.duckdb (tools/build-value-index.py: cell values of small text columns, register flags) read only. Without the file the search has no cell values and no register is known (P12b4)."""
        path = os.path.join(self.parsed, 'valhay.duckdb')
        self.has_vals = os.path.isfile(path)
        self.registers = {}
        if self.has_vals:
            self.main.execute("attach '%s' as vh (read_only)" % path.replace("'", "''"))
            self.registers = {r[0]: r[1] for r in self.main.execute('select series_id, overlap from vh.registers where is_register').fetchall()}

    # ---------------------------------------------------------------- keys (P10e2)
    def _attach_keys(self):
        """Attaches keys.duckdb (link-keys.py: county, tax-ID and SIRUTA columns, and how each raw value maps to a code) read only. Without the file the key arguments refuse (P10e2)."""
        path = os.path.join(self.parsed, 'keys.duckdb')
        self.has_keys = os.path.isfile(path)
        self.key_cache = {}            # target id -> key columns, once computed
        self.county_maps = None        # (codes, folded name -> code), loaded on first use
        self.county_lock = threading.Lock()
        if self.has_keys:
            self.main.execute("attach '%s' as ky (read_only)" % path.replace("'", "''"))

    def need_keys(self):
        if not self.has_keys:
            raise Refusal('keys_unavailable', ('this server has no keys.duckdb: county, cui and siruta filters are not available', 'acest server nu are keys.duckdb: filtrele county, cui și siruta nu sunt disponibile'),
                          ('filter the key column by hand: call describe, then column_values for the exact values', 'filtrează coloana-cheie manual: apelează describe, apoi column_values pentru valorile exacte'))

    def _county_maps(self):
        with self.county_lock:
            if self.county_maps is None:
                best = {}
                for r in self.cat("select raw, value, count(*) as n from ky.key_values where key='county' group by 1, 2"):
                    raw, val, n = r['raw'], r['value'], r['n']
                    f = fold(raw)
                    if f and not f.isdigit() and n > best.get(f, (None, 0))[1]:
                        best[f] = (val, n)
                codes = {r['value'] for r in self.cat("select distinct value from ky.key_values where key='county'")}
                self.county_maps = (codes, {k: v[0] for k, v in best.items()})
            return self.county_maps

    def key_value(self, kind, v):
        """The canonical value of a key from what a user writes: a county code or name (CJ, Cluj, Jud. Cluj), a tax ID (RO 4305857), a SIRUTA code."""
        self.need_keys()
        if kind == 'county':
            codes, names = self._county_maps()
            f = re.sub(r'^(judetul|municipiul|jud\.?)\s+', '', fold(v))
            if f.upper() in codes:
                return f.upper()
            if f in names:
                return names[f]
            raise Refusal('unknown_county', 'no county %r' % str(v)[:40], ('use a county code (%s) or a name such as Cluj' % ' '.join(sorted(codes)), 'folosește un cod de județ (%s) sau un nume, de exemplu Cluj' % ' '.join(sorted(codes))))
        s = re.sub(r'\s+', '', str(v)).upper()
        if kind == 'cui':
            s = re.sub(r'^RO', '', s)
        s = re.sub(r'\.0$', '', s)
        if not s.isdigit() or not (2 <= len(s) <= 10 if kind == 'cui' else 1 <= len(s) <= 7):
            raise Refusal('bad_value', 'bad %s value %r' % (kind, str(v)[:40]), ('a tax ID has 2 to 10 digits (RO is allowed); a SIRUTA code is a number', 'un CUI are 2-10 cifre (RO este permis); un cod SIRUTA este un număr'))
        return str(int(s))

    def key_cols(self, tg):
        """The key columns of a target: {(view column, key): {table id: (source column, resolved_share)}}. In a series, the members' columns map to the canonical names."""
        if not self.has_keys:
            return {}
        if tg['id'] in self.key_cache:
            return self.key_cache[tg['id']]
        if tg['type'] == 'table':
            tids, canon = [tg['id']], None
        else:
            tids = [m['table_id'] for m in tg['members'] if not m['duplicate_of']]
            canon = {(r['table_id'], r['source_name']): r['canonical'] for r in self.cat('select canonical, table_id, source_name from en.series_columns where series_id=?', [tg['id']])}
        out = {}
        for r in self.cat('select table_id, "column" as col, key, resolved_share from ky.key_columns where list_contains(?, table_id)', [tids]):
            c = r['col'] if canon is None else canon.get((r['table_id'], r['col']))
            if c is None:
                continue
            if canon is not None and c in META_COLS:
                c += '_data'
            out.setdefault((c, r['key']), {})[r['table_id']] = (r['col'], r['resolved_share'])
        self.key_cache[tg['id']] = out
        return out

    def key_filter(self, tg, kind, value, key_column, lang):
        """The WHERE part for a key filter: the raw values of keys.duckdb that map to the value, in the key column of the table, or in the key column of each member of a series.
        Returns (sql, params, applied entry, caveats)."""
        cols = dict(tg['cols'])
        cand = {c: m for (c, k), m in self.key_cols(tg).items() if k == kind}
        label = {'county': 'county', 'cui': 'tax ID (cui)', 'siruta': 'SIRUTA'}[kind]
        if key_column and key_column in cand:
            cand = {key_column: cand[key_column]}
        elif key_column and len(cand) > 1:
            raise Refusal('key_column', 'key_column %r is no %s column of this %s' % (str(key_column)[:40], label, tg['type']), ('use one of: %s' % ', '.join(sorted(cand)), 'folosește una din: %s' % ', '.join(sorted(cand))))
        if not cand:
            others = sorted({c for (c, k) in self.key_cols(tg)})
            raise Refusal('no_key_column', 'this %s has no %s column' % (tg['type'], label),
                          ('filter with filters on a column of the table instead (call describe: %s)%s' % (', '.join(c[0] for c in tg['cols'][:12]), '; its key columns are: %s' % ', '.join(others) if others else ''),
                           'filtrează cu filters pe o coloană a tabelului (apelează describe: %s)%s' % (', '.join(c[0] for c in tg['cols'][:12]), '; coloanele-cheie sunt: %s' % ', '.join(others) if others else '')))
        if len(cand) > 1:
            raise Refusal('key_column_needed', 'this %s has %d %s columns: %s' % (tg['type'], len(cand), label, ', '.join(sorted(cand))),
                          ('call again with key_column set to one of them', 'apelează din nou cu key_column setat la una dintre ele'))
        col, members = next(iter(cand.items()))
        ty = cols[col]
        rows = self.cat('select table_id, "column" as col, raw from ky.key_values where key=? and value=? and list_contains(?, table_id)', [kind, value, list(members)])
        per = {}                      # table id -> set of literals
        raws = []
        for r in rows:
            if members[r['table_id']][0] != r['col']:
                continue
            try:
                lit = int(float(r['raw'])) if ty == 'BIGINT' and float(r['raw']) == int(float(r['raw'])) else float(r['raw']) if ty == 'DOUBLE' else r['raw'] if ty == 'VARCHAR' else None
            except ValueError:
                lit = None
            if lit is None:
                continue
            per.setdefault(r['table_id'], set()).add(lit)
            if r['raw'] not in raws:
                raws.append(r['raw'])
        q = qid(col)
        if tg['type'] == 'table':
            lits = sorted(per.get(tg['id'], ()), key=str)
            sql, params = ('%s in (%s)' % (q, ','.join('?' * len(lits))), lits) if lits else ('false', [])
        else:
            groups = {}
            for tid, lits in per.items():
                groups.setdefault(tuple(sorted(lits, key=str)), []).append(tid)
            parts, params = [], []
            for lits, tids in groups.items():
                parts.append('(table_id in (%s) and %s in (%s))' % (','.join('?' * len(tids)), q, ','.join('?' * len(lits))))
                params += sorted(tids) + list(lits)
            sql = '(' + ' or '.join(parts) + ')' if parts else 'false'
        applied = {'column': col, 'op': 'in', 'key': kind, 'value': value, 'raw_values': raws[:10], 'raw_values_count': len(raws)}
        cav = []
        low = [members[t][1] for t in members if members[t][1] is not None and members[t][1] < 0.995]
        if low:
            cav.append(tr(lang, 'In %d of the files that have this key column, some values do not resolve to a code (lowest share %.0f%%, for example a misspelled name): rows with such a value are not in the filter. Call column_values to see the codes.' % (len(low), 100 * min(low)),
                          'În %d din fișierele cu această coloană-cheie, unele valori nu se rezolvă la un cod (cea mai mică pondere %.0f%%, de exemplu un nume scris greșit): rândurile cu o asemenea valoare nu sunt în filtru. Apelează column_values ca să vezi codurile.' % (len(low), 100 * min(low))))
        if tg['type'] == 'series':
            n_all = len([m for m in tg['members'] if not m['duplicate_of']])
            applied['files_with_value'] = len(per)
            if len(members) < n_all:
                cav.append(tr(lang, '%d of %d files have no %s column and give no rows for this filter.' % (n_all - len(members), n_all, label),
                              '%d din %d fișiere nu au coloană %s și nu dau rânduri pentru acest filtru.' % (n_all - len(members), n_all, label)))
        return sql, params, applied, cav

    def key_tables(self, kind, value):
        return [r['table_id'] for r in self.cat('select distinct table_id from ky.key_values where key=? and value=?', [kind, value])]

    def key_sets(self, kind, value):
        """(table ids, series ids) that have rows with the key value."""
        tids = self.key_tables(kind, value)
        sids = [r['series_id'] for r in self.cat('select distinct series_id from en.series_members where list_contains(?, table_id)', [tids])] if tids else []
        return set(tids), set(sids)

    def annotate_keys(self, tg, columns, codes=False):
        """Adds `key` and `resolved_share` to the key columns of a describe answer; for a county column also the codes found (up to 42)."""
        kc = self.key_cols(tg)
        if not kc:
            return
        by = {c['name']: c for c in columns}
        for (col, kind), members in sorted(kc.items()):
            c = by.get(col)
            if c is None:
                continue
            c['key'] = kind
            c['resolved_share'] = round(sum(s for _, s in members.values()) / len(members), 3)
            if tg['type'] == 'series':
                c['key_files'] = len(members)
            if codes and kind == 'county':
                found = set()
                for r in self.cat("select distinct table_id, \"column\" as col, value from ky.key_values where key='county' and list_contains(?, table_id)", [list(members)]):
                    if members[r['table_id']][0] == r['col']:
                        found.add(r['value'])
                c['county_codes'] = sorted(found)[:42]

    def keys_lookup(self, kind, raw, limit=50, offset=0, tier=None):
        """REST: the tables and series that have rows for a county or a tax ID (P10e2). `rows` is the size of the table (the file), not the count of matching rows."""
        self.page(limit, offset)
        try:
            value = self.key_value(kind, raw)
        except Refusal as e:
            raise ApiError(404 if e.code == 'keys_unavailable' or e.code == 'unknown_county' else 400, e.text('en')[0] + '. ' + e.text('en')[1])
        tids = self.key_tables(kind, value)
        want = {x.strip().upper() for x in (tier or '').split(',') if x.strip()}
        rows = self.cat(self.BASE + ' where list_contains(?, t.table_id)', [tids]) if tids else []
        dup = {r['table_id'] for r in self.cat('select table_id from en.series_members where duplicate_of is not null and list_contains(?, table_id)', [tids])} if tids else set()
        sers, items = {}, []
        for t in rows:
            if t['series_id']:
                g = sers.setdefault(t['series_id'], {'files': 0, 'rows': 0, 'tier_a': 0})
                g['files'] += 1
                if t['table_id'] not in dup:
                    g['rows'] += t['data_rows']
                g['tier_a'] += t['tier'] == 'A'
            else:
                items.append({'type': 'table', 'id': t['table_id'], 'title': t['ds_title'], 'organization': t['org_title'], 'rows': t['data_rows'], 'tier': t['tier'],
                              'link': '/v1/tables/%s' % t['table_id'], 'rows_link': '/v1/tables/%s/rows' % t['table_id']})
        if sers:
            for r in self.cat('select series_id, title, org_title from en.series where list_contains(?, series_id)', [sorted(sers)]):
                g = sers[r['series_id']]
                items.append({'type': 'series', 'id': r['series_id'], 'title': r['title'], 'organization': r['org_title'], 'files_with_value': g['files'], 'rows': g['rows'],
                              'tier': 'A' if g['tier_a'] >= 0.8 * g['files'] else 'B', 'link': '/v1/series/%s' % r['series_id'], 'rows_link': '/v1/series/%s/rows' % r['series_id']})
        n_tables, n_series = sum(i['type'] == 'table' for i in items), sum(i['type'] == 'series' for i in items)
        if want:
            items = [i for i in items if (i['tier'] or '') in want]
        items.sort(key=lambda i: (-(i['rows'] or 0), i['id']))
        out = {'key': kind, 'value': value, 'tables': n_tables, 'series': n_series, 'files_in_series': len(rows) - n_tables, 'total': len(items),
               'items': items[offset:offset + limit], 'limit': limit, 'offset': offset,
               'note': 'rows is the size of the table or series (the files that have the value), not the count of rows for the value. Use the rows_link with a filter, or the MCP tool query with county, cui or siruta.'}
        if kind == 'cui':
            n = self.cat('select institutie_id, name, county from ky.cui_names where cui=?', [int(value)])
            if n:
                out['institution'] = {'name': n[0]['name'], 'county': n[0]['county'], 'institutie_id': n[0]['institutie_id']}
                out['names_source'] = 'Institution names: institutii-publice (org.gov2.ro)'
        return out

    def ensure_views(self, sql):
        """Makes the table views that the statement names (P12c1). A name without a table is left alone: the statement then fails as before."""
        for v in set(VIEW_RE.findall(sql)):
            if v not in self.made:
                self.ensure_view(v)

    def ensure_view(self, v):
        with self.table_lock:
            if v in self.made:
                return True
            m = re.fullmatch(r't_(.+)_s(\d+)_t(\d+)', v)
            if not m:
                return False
            tid = '%s/%s/%s' % (m.group(1).replace('_', '-'), m.group(2), m.group(3))
            row = self.main.cursor().execute('select parquet_path from cat.tables where table_id=?', [tid]).fetchall()
            if not row or view_name(tid) != v:
                return False
            full = os.path.realpath(os.path.join(self.parsed, row[0][0]))
            if not full.startswith(os.path.realpath(self.tables_dir) + os.sep) or not os.path.isfile(full):
                log.warning('skip table %s: parquet missing or outside tables/', tid)
                return False
            cur = self.sql.cursor()
            try:
                cur.execute('create or replace view %s as select * from read_parquet(\'%s\')' % (v, full.replace("'", "''")))
            finally:
                cur.close()
            self.made.add(v)
            return True

    def _lock_sql(self):
        c = self.sql
        c.execute("set memory_limit='%s'" % self.memory_limit.replace("'", ""))
        c.execute('set threads=2')
        allowed = [os.path.realpath(self.tables_dir), os.path.join(os.path.realpath(self.parsed), 'series')]     # series/: the materialized series (P12a2)
        c.execute("set allowed_directories=[%s]" % ', '.join("'%s'" % a.replace("'", "''") for a in allowed))
        c.execute('set enable_external_access=false')
        c.execute('set lock_configuration=true')
        # Prove that a view still reads after the lock: make the view of the first table (the others are made on first use).
        first = self.main.execute('select table_id from cat.tables limit 1').fetchall()
        if first:
            v = view_name(first[0][0])
            if self.ensure_view(v):
                c.execute('select count(*) from %s' % v).fetchall()

    # ---------------------------------------------------------------- helpers
    def run(self, sql, params=(), limit=None):
        """Runs a statement on the sandbox connection with a time limit; returns (names, rows, truncated)."""
        self.ensure_views(sql)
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
        c['keys'] = self.has_keys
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

    def _values(self, view, typ, name, q, limit, extra=None):
        if typ is None:
            raise ApiError(404, 'unknown column %s' % name)
        if not 1 <= limit <= 200:
            raise ApiError(400, 'limit must be 1..200')
        col = qid(name)
        num = typ in ('BIGINT', 'DOUBLE')
        st = self.run('select count(*), count(%s), count(distinct %s)%s from %s%s' % (col, col, ', min(%s), max(%s)' % (col, col) if num else '', view,
                                                                                  ' where ' + extra if extra else ''))[1][0]
        w, p = '%s is not null' % col, []
        if extra:
            w += ' and ' + extra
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
            self.ensure_views(view)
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
        """One statement at a time: a second call waits up to sql_wait seconds, then gets 429."""
        if not self.sql_gate.acquire(timeout=self.sql_wait):
            raise ApiError(429, 'another SQL statement is running; wait a few seconds and send it again', retry_after=int(self.sql_wait) or 1)
        try:
            return self._run_sql(sql)
        finally:
            self.sql_gate.release()

    def _run_sql(self, sql):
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
                src.append(dict(self.source(r[0]), table_id=tid, organization=r[0]['org_title'], dataset=r[0]['ds_title']))
        for sid in sids:
            if sid in self.series_cols:
                src.append(dict(self.series_source(sid), series_id=sid, organization=self.series_row(sid)['org_title'], dataset=self.series_row(sid)['title']))
        return {'columns': names, 'rows': rows, 'row_limit': SQL_ROWS, 'truncated': trunc, 'source': src}

    # ---------------------------------------------------------------- MCP tools (P12b)
    def _hay(self):
        """One text per table with its column names and header texts, for find_data (built once)."""
        if not self.hay_ready:
            self.main.execute("create or replace table colhay as select table_id, strip_accents(lower(string_agg(name || ' ' || coalesce(source_text, ''), ' '))) as hay "
                              "from cat.columns group by 1")
            self.main.execute("create or replace table filehay as select t.table_id, strip_accents(lower(coalesce(x.name, '') || ' ' || coalesce(x.description, '') || ' ' || "
                              "coalesce(regexp_extract(x.url, '[^/]*$'), '') || ' ' || coalesce(left(d.notes, 600), ''))) as hay "
                              "from cat.tables t join cat.resources r on r.resource_id = t.resource_id left join dres x on x.id = t.resource_id left join ds d on d.id = r.package_id")
            self.main.execute("create or replace table serieshay as select m.series_id, string_agg(distinct f.hay, ' ') as hay "
                              "from en.series_members m join filehay f on f.table_id = m.table_id where m.duplicate_of is null group by 1")
            self.main.execute("create or replace table memhay as select t.table_id, strip_accents(lower(coalesce(x.name, '') || ' ' || coalesce(regexp_extract(x.url, '[^/]*$'), '') || ' ' || coalesce(t.notes, ''))) as hay, "
                              "coalesce(x.name, regexp_extract(x.url, '[^/]*$')) as fname "
                              "from cat.tables t join cat.resources r on r.resource_id = t.resource_id left join dres x on x.id = t.resource_id")
            self.main.execute('create or replace table valtab(table_id varchar, hay varchar)')
            self.main.execute('create or replace table valser(series_id varchar, hay varchar)')
            if self.has_vals:
                self.main.execute("insert into valtab select table_id, array_to_string(vals, ' | ') from vh.vals")
                self.main.execute("insert into valser select m.series_id, array_to_string(list_slice(list_distinct(flatten(list(v.vals))), 1, %d), ' | ') "
                                  "from en.series_members m join vh.vals v on v.table_id = m.table_id where m.duplicate_of is null group by 1" % SERIES_VALUES)
            self.alias = {}                    # organization title -> its short names, lower case, separated by a space (P12b3)
            for (title,) in self.main.execute('select distinct org_title from ds where org_title is not null').fetchall():
                a = org_aliases(title)
                if a:
                    self.alias[title] = ' '.join(a)
            self.main.execute('create or replace table orgx(org_title varchar, alias varchar)')
            if self.alias:
                self.main.execute('insert into orgx select unnest(?::varchar[]), unnest(?::varchar[])', [list(self.alias), list(self.alias.values())])
            self.hay_ready = True

    # search texts: a title part (weight 2) and other parts (weight 1) of a series and of a table (P12b4: cell values, word weights)
    S_FROM = 'en.series s left join serieshay sh on sh.series_id = s.series_id left join orgx ox on ox.org_title = s.org_title left join valser vs on vs.series_id = s.series_id'
    S_TITLE = "strip_accents(lower(s.title || ' ' || coalesce(s.org_title, '') || ' ' || coalesce(ox.alias, '')))"
    S_REST = ("strip_accents(lower(s.signature || ' ' || array_to_string(s.column_names, ' ')))", "coalesce(sh.hay, '')", "coalesce(vs.hay, '')")
    T_FROM = ('cat.tables t join cat.resources r on r.resource_id = t.resource_id left join ds d on d.id = r.package_id join en.table_class tc on tc.table_id = t.table_id '
              'left join orgx ox on ox.org_title = d.org_title left join colhay h on h.table_id = t.table_id left join filehay fh on fh.table_id = t.table_id '
              'left join valtab vt on vt.table_id = t.table_id left join en.series_members sm on sm.table_id = t.table_id')
    T_TITLE = "strip_accents(lower(coalesce(d.title,'') || ' ' || coalesce(t.sheet_name,'') || ' ' || coalesce(d.org_title,'') || ' ' || coalesce(ox.alias, '')))"
    T_REST = ("coalesce(h.hay, '')", "coalesce(fh.hay, '')", "coalesce(vt.hay, '')")
    T_DOCS = "tc.tier in ('A', 'B') and sm.series_id is null"      # a table that is a card of its own

    @staticmethod
    def score_sql(title, rest, words, weights):
        """The score of a card: for each query word its weight times 2 (word in the title part) or 1 (in another part). Returns (SQL, parameters)."""
        t, p = '0', []
        for (_, wd, fn), wt in zip(words, weights):
            t += ' + %r * (case when %s(%s, ?) then %d when %s then %d else 0 end)' % (float(wt), fn, title, TITLE_SCORE, ' or '.join('%s(%s, ?)' % (fn, r) for r in rest), REST_SCORE)
            p += [wd] * (1 + len(rest))
        return t, p

    def word_weights(self, qw):
        """The weight of each query word: ln(1 + N / df), with N the number of cards (series and single tables) and df the number of cards that have the word.
        A common word ("achizitii") weighs less than a rare one ("lulucf"). The df of a word is counted once (cache)."""
        new = [w for w in qw if (w[1], w[2]) not in self.df_cache]
        if new:
            sc, sp = '', []
            tc_, tp = '', []
            for _, wd, fn in new:
                sc += ', sum(case when %s then 1 else 0 end)' % ' or '.join('%s(%s, ?)' % (fn, x) for x in (self.S_TITLE,) + self.S_REST)
                sp += [wd] * (1 + len(self.S_REST))
                tc_ += ', sum(case when %s then 1 else 0 end)' % ' or '.join('%s(%s, ?)' % (fn, x) for x in (self.T_TITLE,) + self.T_REST)
                tp += [wd] * (1 + len(self.T_REST))
            a = self.cat('select count(*) as n%s from %s' % (sc, self.S_FROM), sp)[0]
            b = self.cat('select count(*) as n%s from %s where %s' % (tc_, self.T_FROM, self.T_DOCS), tp)[0]
            self.n_docs = a['n'] + b['n']
            va, vb = list(a.values())[1:], list(b.values())[1:]
            for w, x, y in zip(new, va, vb):
                self.df_cache[(w[1], w[2])] = int(x or 0) + int(y or 0)
        n = self.n_docs or 1
        return [(math.log(1 + n / self.df_cache[(w[1], w[2])]) if self.df_cache[(w[1], w[2])] else 1.0) * (NUMBER_WEIGHT if w[0].isdigit() and not YEAR_RE.fullmatch(w[0]) else 1.0) for w in qw]

    def find_data(self, query='', organization='', period='', kind='', include_unchecked=False, limit=10, lang='ro', county='', cui=''):
        self._hay()
        key_t = key_s = None                      # tables and series that have the county or the tax ID (P10e2)
        key_f = {}
        for kind_k, v in (('county', county), ('cui', cui)):
            if v not in ('', None):
                value = self.key_value(kind_k, v)
                key_f[kind_k] = value
                ts, ss = self.key_sets(kind_k, value)
                key_t, key_s = (ts, ss) if key_t is None else (key_t & ts, key_s & ss)
        if not 1 <= limit <= 30:
            raise Refusal('bad_argument', 'limit must be 1..30', ('use a limit from 1 to 30', 'folosește o limită de la 1 la 30'))
        if kind and kind not in KINDS:
            raise Refusal('bad_argument', 'kind must be one of %s' % ', '.join(KINDS), ('omit kind, or use one of the listed values', 'omite kind sau folosește una din valorile listate'))
        qw = query_words(query)
        weights = self.word_weights(qw) if qw else []
        tiers = ('A', 'B') if include_unchecked else ('A',)
        period = (period or '').strip()
        org_rx = '(^| )%s( |$)' % re.escape(strip_text(organization).strip())      # an acronym of the organization (P12b3)
        # --- series
        score_t, score_p = self.score_sql(self.S_TITLE, self.S_REST, qw, weights)
        w, p = ['st.a >= 0.8' if not include_unchecked else 'st.ab >= 0.8'], []
        if qw:
            w.append('(%s) > 0' % score_t)
            p += score_p
        if organization:
            w.append("(s.organization = ? or contains(strip_accents(lower(coalesce(s.org_title,''))), strip_accents(lower(?))) or regexp_matches(coalesce(ox.alias, ''), ?))")
            p += [organization, organization, org_rx]
        if kind:
            w.append('st.kind = ?')
            p.append(kind)
        if key_s is not None:
            w.append('list_contains(?, s.series_id)')
            p.append(sorted(key_s))
        ser = self.cat("with st as (select m.series_id, avg((tc.tier = 'A')::int) as a, avg((tc.tier in ('A', 'B'))::int) as ab, mode(tc.kind) as kind, sum(t.data_rows) as nrows "
                       "from en.series_members m left join en.table_class tc on tc.table_id = m.table_id join cat.tables t on t.table_id = m.table_id "
                       "where m.duplicate_of is null group by 1) "
                       "select s.*, st.a, st.ab, st.kind, st.nrows, " + score_t + " as score from " + self.S_FROM + " join st on st.series_id = s.series_id where " + ' and '.join(w) +
                       " order by score desc, s.members desc, s.series_id", score_p + p)
        if period:      # a month finds the quarter and the year that hold it (P12b4)
            ser = [s for s in ser if period_in(s['first_period'], '', period) and period_in(s['last_period'], period, '')] if period_months(period) else \
                  [s for s in ser if (s['first_period'] or '')[:len(period)] <= period <= (s['last_period'] or '')[:len(period)]]
        cards = []
        for s in ser:
            tier = 'A' if s['a'] >= 0.8 else 'B'
            cav = []
            if tier != 'A':
                cav.append(tr(lang, 'tier B: not checked, compare with the file', 'nivel B: neverificat, compară cu fișierul'))
            if s['dup_periods']:
                cav.append(tr(lang, '%d files share a period with another file' % s['dup_periods'], '%d fișiere au aceeași perioadă ca alt fișier' % s['dup_periods']))
            if s['weak_members']:
                cav.append(tr(lang, '%d periods are a weak guess' % s['weak_members'], '%d perioade sunt estimate slab' % s['weak_members']))
            cards.append({'id': s['series_id'], 'type': 'series', 'title': s['title'], 'organization': s['org_title'],
                          'period_from': s['first_period'], 'period_to': s['last_period'], 'files': s['members'], 'rows': s['nrows'],
                          'columns': len(s['column_names']), 'kind': s['kind'], 'tier': tier, **({'register': True} if s['series_id'] in self.registers else {}), 'column_names': s['column_names'][:8], 'caveats': cav, '_score': s['score'], '_size': s['members'],
                          '_text': strip_text(s['title'] + ' ' + ' '.join(s['column_names'])), '_title': s['title'], '_cols': s['column_names']})
        in_series = {c['id'] for c in cards}
        # --- single tables (those that belong to a matching series are left out)
        score_t, score_p = self.score_sql(self.T_TITLE, self.T_REST, qw, weights)
        w, p = ['tc.tier in (%s)' % ','.join('?' * len(tiers))], list(tiers)
        w.append("tc.kind in ('data', 'lookup')" if not kind and not include_unchecked else 'tc.kind = ?' if kind else "tc.kind in ('data', 'lookup', 'text', 'layout')")      # tier B on request shows layout and text tables too (P12b4)
        if kind:
            p.append(kind)
        if qw:
            w.append('(%s) > 0' % score_t)
            p += score_p
        if organization:
            w.append("(d.org_name = ? or contains(strip_accents(lower(coalesce(d.org_title,''))), strip_accents(lower(?))) or regexp_matches(coalesce(ox.alias, ''), ?))")
            p += [organization, organization, org_rx]
        if period:
            w.append("contains(coalesce(d.title,'') || ' ' || coalesce(t.sheet_name,''), ?)")
            p.append(period[:4])
        if key_t is not None:
            w.append('list_contains(?, t.table_id)')
            p.append(sorted(key_t))
        if in_series:
            w.append('(sm.series_id is null or sm.series_id not in (%s))' % ','.join('?' * len(in_series)))
            p += sorted(in_series)
        rows = self.cat("select t.table_id, t.data_rows, t.columns, t.confidence, t.sheet_name, t.sheet_index, t.table_index, d.title as ds_title, d.org_title, tc.kind, tc.tier, sm.series_id, h.hay as colhay, "
                        + score_t + " as score from " + self.T_FROM + " where " + ' and '.join(w) + " order by score desc, t.confidence desc, t.table_id limit ?", score_p + p + [limit])
        ids = [r['table_id'] for r in rows]
        names = {}
        if ids:
            for c in self.cat('select table_id, name from cat.columns where position <= 8 and table_id in (%s) order by table_id, position' % ','.join('?' * len(ids)), ids):
                names.setdefault(c['table_id'], []).append(c['name'])
        for r in rows:
            cav = []
            if r['tier'] != 'A':
                cav.append(tr(lang, 'tier B: not checked, compare with the file', 'nivel B: neverificat, compară cu fișierul'))
            if r['confidence'] < 0.9:
                cav.append(tr(lang, 'parser confidence %.2f' % r['confidence'], 'încrederea parserului %.2f' % r['confidence']))
            title = r['ds_title'] or ''
            if r['sheet_index'] or r['table_index']:
                title += ' / %s' % (r['sheet_name'] or 'sheet %d' % r['sheet_index'])
            cards.append({'id': r['table_id'], 'type': 'table', 'title': title, 'organization': r['org_title'], 'period_from': None, 'period_to': None,
                          'rows': r['data_rows'], 'columns': r['columns'], 'kind': r['kind'], 'tier': r['tier'], 'column_names': names.get(r['table_id'], []),
                          'series_id': r['series_id'], 'caveats': cav, '_score': r['score'], '_size': 0,
                          '_text': strip_text((r['ds_title'] or '') + ' ' + (r['sheet_name'] or '')) + ' ' + (r['colhay'] or ''), '_title': r['ds_title'] or '', '_cols': names.get(r['table_id'], [])})
        cards.sort(key=lambda c: (-c['_score'], c['type'] != 'series', -c['_size']))      # a better match first; at equal score a series before a table
        cards = cards[:limit]
        self.add_context(cards)
        best = (0, [])                                       # share of the content words of the query in the title, the context, the organization, a column name or a cell value (P12b3, P12b4)
        vals = {}
        if cards:
            ids = [c['id'] for c in cards]
            for r in self.cat('select series_id as id, hay from valser where series_id in (%s) union all select table_id, hay from valtab where table_id in (%s)' % (','.join('?' * len(ids)), ','.join('?' * len(ids))), ids + ids):
                vals[r['id']] = r['hay']
        card_text = {}
        for c in cards:
            text = strip_text(c['_title'] + ' ' + (c.get('context') or '') + ' ' + (c['organization'] or '')) + ' ' + self.alias.get(c['organization'], '') + ' ' + c['_text'] + ' ' + (vals.get(c['id']) or '')
            card_text[c['id']] = text
            found = [w[0] for w in qw if word_in(w, text)]
            share = len(found) / len(qw) if qw else 1.0
            c['match'] = 'good' if share >= MATCH_GOOD else 'weak' if found else 'none'
            if share > best[0] or not best[1]:
                best = (share, found)
        if qw:
            self.add_matching_files(cards, qw)
        found = best[1] if cards else []
        keep = ('id', 'type', 'title', 'subtitle', 'organization', 'period_from', 'period_to', 'files', 'rows', 'match', 'tier', 'matching_files', 'register', 'differs')      # a short card (P12b3, P12b4)
        cards = [dict({k: c[k] for k in keep if k in c}, column_names=c['column_names'][:5]) for c in cards]
        match = 'none' if not cards else 'good' if not qw else max((c['match'] for c in cards), key=('none', 'weak', 'good').index)
        rare = [(self.df_cache[(w[1], w[2])], -len(w[0]), w) for w in qw if not w[0].isdigit()]      # the rarest content word of the query (P12b4)
        coverage, rarest = 'found', None
        if rare:
            rarest = min(rare, key=lambda x: x[:2])[2]
            if not any(word_in(rarest, t) for t in card_text.values()):
                coverage = 'absent'
        out = {'cards': cards, 'count': len(cards), 'tiers_shown': list(tiers), 'match': match,
               'words_found': found, 'words_missing': [w[0] for w in qw if w[0] not in found],
               'note': tr(lang, 'Series come first. Call describe with an id for the columns and the context. A card shows 5 column names.', 'Seriile vin primele. Apelează describe cu un id pentru coloane și context. Un card arată 5 nume de coloane.')}
        out['coverage'] = coverage
        if key_f:
            out['key_filters'] = key_f
            out['key_note'] = tr(lang, 'Only cards whose table, or a file of the series, has rows with this key value (from keys.duckdb). Pass county, cui or siruta to query to filter the rows.',
                                 'Doar cardurile al căror tabel, sau un fișier al seriei, are rânduri cu această valoare de cheie (din keys.duckdb). Dă county, cui sau siruta lui query ca să filtrezi rândurile.')
        if coverage == 'absent':
            out['coverage_note'] = tr(lang, 'No card has the word "%s", the rarest content word of your query. The topic may not be on data.gov.ro, or the word is in another language or form: search again with its Romanian form or a synonym; if that finds nothing too, say that the data is not on data.gov.ro, and do not use a card that only looks close.' % rarest[0],
                                      'Niciun card nu are cuvântul „%s”, cel mai rar cuvânt de conținut din interogare. Subiectul poate lipsi de pe data.gov.ro sau cuvântul este în altă limbă ori formă: caută din nou cu forma românească sau cu un sinonim; dacă nici așa nu găsești, spune că datele nu sunt pe data.gov.ro și nu folosi un card care doar seamănă.' % rarest[0])
        if match != 'good':
            out['match_note'] = tr(lang, 'Under 60% of your content words are in a title, a context or an organization (see words_missing). The data may not be on data.gov.ro. Read the context of a card with describe before you use it.',
                                   'Sub 60% din cuvintele tale de conținut sunt într-un titlu, un context sau o organizație (vezi words_missing). Datele pot lipsi de pe data.gov.ro. Citește contextul unui card cu describe înainte să-l folosești.')
        if not cards:
            out['hint'] = tr(lang, 'No result. Try fewer or other words (Romanian words work best), or set include_unchecked to true.',
                             'Niciun rezultat. Încearcă mai puține sau alte cuvinte (merg cel mai bine cele românești) sau include_unchecked=true.')
        return out

    def add_matching_files(self, cards, qw):
        """Adds `matching_files` to the series cards: up to 3 member files whose file name, resource name or title rows have the most query words."""
        sids = [c['id'] for c in cards if c['type'] == 'series']
        if not sids:
            return
        rows = self.cat("select m.series_id, m.table_id, m.period, h.hay, h.fname from en.series_members m join memhay h on h.table_id = m.table_id "
                        "where m.duplicate_of is null and m.series_id in (%s)" % ','.join('?' * len(sids)), sids)
        by = {}
        for r in rows:
            n = sum(word_in(w, r['hay']) for w in qw)
            by.setdefault(r['series_id'], []).append((n, r['period'] or '', r))
        for c in cards:
            ms = by.get(c['id'])
            if not ms or max(n for n, _, _ in ms) == 0 or (len({n for n, _, _ in ms}) == 1 and len(ms) > 3):      # no file stands out: list none
                continue
            top = [x for x in sorted(sorted(ms, key=lambda x: x[1], reverse=True), key=lambda x: -x[0]) if x[0] > 0][:3]      # most words first, then the newest period
            c['matching_files'] = [{'table_id': r['table_id'], 'period': r['period'], 'file': (r['fname'] or '')[:70]} for _, _, r in top]

    # ---- context, subtitles, same-title cards (P12b2)
    def contexts(self, tids):
        """table id -> the title rows above the header, the sheet, the file name and description, and the dataset description."""
        if not tids:
            return {}
        rows = self.cat("select t.table_id, t.notes, t.sheet_name, x.name as res_name, regexp_extract(x.url, '[^/]*$') as file_name, x.description as res_desc, d.notes as ds_notes "
                        "from cat.tables t join cat.resources r on r.resource_id = t.resource_id left join dres x on x.id = t.resource_id left join ds d on d.id = r.package_id "
                        "where t.table_id in (%s)" % ','.join('?' * len(tids)), list(tids))
        for r in rows:
            if r['notes'] and not re.search(r'[^\W\d_]', r['notes']):      # title rows without a letter (a number only) say nothing
                r['notes'] = ''
        return {r['table_id']: r for r in rows}

    @staticmethod
    def context_text(c):
        parts = []
        if c.get('notes'):
            parts.append(c['notes'])
        name = c.get('res_name') or ''
        if c.get('file_name') and c['file_name'] != name:
            name = (name + ' (' + c['file_name'] + ')').strip()
        if name:
            parts.append('file: ' + name)
        if c.get('res_desc') and c['res_desc'] != c.get('res_name'):
            parts.append(c['res_desc'])
        t = ' | '.join(parts)
        return t[:CONTEXT_CHARS - 1] + '…' if len(t) > CONTEXT_CHARS else t

    def latest_member(self, sids):
        """series id -> the table id of its newest member that is not a content duplicate."""
        if not sids:
            return {}
        rows = self.cat("select series_id, arg_max(table_id, coalesce(period, '')) as tid from en.series_members where duplicate_of is null and series_id in (%s) group by 1"
                        % ','.join('?' * len(sids)), list(sids))
        return {r['series_id']: r['tid'] for r in rows}

    def add_context(self, cards):
        """Adds `context`, `subtitle` and, for cards with the same title, `same_title_as`. The subtitle names what the other cards of that title do not have."""
        rep = self.latest_member([c['id'] for c in cards if c['type'] == 'series'])
        rep_of = {c['id']: (rep.get(c['id']) if c['type'] == 'series' else c['id']) for c in cards}
        ctx = self.contexts([t for t in rep_of.values() if t])
        groups = {}
        for c in cards:
            groups.setdefault(strip_text(c['_title']).strip(), []).append(c)
        for c in cards:
            x = ctx.get(rep_of[c['id']]) or {}
            c['context'] = self.context_text(x)
            c['_parts'] = {'sheet': (x.get('sheet_name') or '').strip(), 'title rows': (x.get('notes') or '').strip()[:90], 'file': (x.get('res_name') or x.get('file_name') or '').strip()[:90]}
        for g in groups.values():
            for c in g:
                others = [o for o in g if o is not c]
                subs = []
                for k in ('sheet', 'title rows', 'file') if others else ('title rows', 'file', 'sheet'):
                    v = c['_parts'][k]
                    if v and all(o['_parts'][k] != v for o in others):
                        subs.append('%s: %s' % (k, v))
                mine = [n for n in c['_cols'] if all(n not in o['_cols'] for o in others)] if others else []
                if mine:
                    subs.append('columns: ' + ', '.join(mine[:4]))
                if others and not subs:
                    subs.append('%s files, %s to %s' % (c.get('files', 1), c.get('period_from') or '?', c.get('period_to') or '?') if c['type'] == 'series' else 'table %s' % c['id'])
                if not others:
                    subs = [subs[0]] if subs else []
                c['subtitle'] = '; '.join(subs[:2])[:160] or None
                if others:
                    c['same_title_as'] = [o['id'] for o in others]
                    d = []                      # `differs` (P12b4): the file name, the period range and the first 3 column names that the others lack
                    if c['_parts']['file']:
                        d.append('file: %s' % c['_parts']['file'][:50])
                    if c['type'] == 'series':
                        d.append('%s files, %s to %s' % (c.get('files', 1), c.get('period_from') or '?', c.get('period_to') or '?'))
                    if mine:
                        d.append('columns: ' + ', '.join(mine[:3]))
                    c['differs'] = '; '.join(d)[:200] or 'id %s' % c['id']
        for c in cards:
            del c['_parts']

    # ---- files that share a period (P12b2)
    def period_hashes(self, sid, periods, total_rows):
        """One pass over the series view: {(period, table_id): set of row hashes} for the given periods. A row = its values in the series columns (so a renamed column does not matter).
        A series of more than 500,000 rows is sampled: 1 row in 8, chosen by the row hash, so all files give the same rows. On a timeout the sets are empty (no overlap is found)."""
        view, cols = self.series_view(sid)
        names = ', '.join(qid(n) for n, _ in cols if n not in META_COLS and n != '_total')
        k = 8 if total_rows > 500000 else 1
        sets = {}
        try:
            _, rows, _ = self.run('select distinct period, table_id, h from (select period, table_id, hash(%s) as h from %s where period in (%s)) where h %% %d = 0'
                                  % (names, view, ','.join('?' * len(periods)), k), periods)
        except ApiError:
            return sets
        for per, tid, h in rows:
            sets.setdefault((per, tid), set()).add(h)
        return sets

    def period_groups(self, sid):
        """Groups the files of a series that share a period. Cause `same_file`: tables of one file. Cause `overlap`: files from several resources whose rows
        overlap by OVERLAP or more (the newest file of such a cluster is kept). Cause `separate`: files with separate rows (other lists); all are kept.
        Returns a list of {period, cause, files: [{table_id, resource, rows, kept}]}; the result is cached for each series."""
        if sid in self.dup_groups:
            return self.dup_groups[sid]
        rows = self.cat("select m.period, m.table_id, t.resource_id, t.sheet_name, t.data_rows as rows, x.name as resource, d.metadata_modified as modified "
                        "from en.series_members m join cat.tables t on t.table_id = m.table_id join cat.resources r on r.resource_id = t.resource_id "
                        "left join dres x on x.id = t.resource_id left join ds d on d.id = r.package_id "
                        "where m.series_id = ? and m.duplicate_of is null and m.period is not null order by m.period, m.table_id", [sid])
        by = {}
        for r in rows:
            by.setdefault(r['period'], []).append(r)
        out = []
        many = [p for p, ms in by.items() if len({m['resource_id'] for m in ms}) > 1]
        hs = self.period_hashes(sid, many, sum(r['rows'] or 0 for r in rows)) if many else {}

        def overlap(a, b):
            x, y = hs.get((a['period'], a['table_id']), set()), hs.get((b['period'], b['table_id']), set())
            return len(x & y) / min(len(x), len(y)) if x and y else 0.0
        for period, ms in by.items():
            if len(ms) < 2:
                continue
            files = [{'table_id': m['table_id'], 'resource': m['resource'], 'sheet': m['sheet_name'], 'rows': m['rows'], 'kept': True} for m in ms]
            if len({m['resource_id'] for m in ms}) == 1:
                out.append({'period': period, 'cause': 'same_file', 'files': files})
                continue
            parent = list(range(len(ms)))             # clusters of overlapping files (files of one resource never join each other)
            find = lambda i: i if parent[i] == i else find(parent[i])
            for i in range(len(ms)):
                for j in range(i + 1, len(ms)):
                    if ms[i]['resource_id'] != ms[j]['resource_id'] and overlap(ms[i], ms[j]) >= OVERLAP:
                        parent[find(i)] = find(j)
            clusters = {}
            for i in range(len(ms)):
                clusters.setdefault(find(i), []).append(i)
            for idx in clusters.values():
                if len(idx) > 1:           # keep the file of the newest dataset; at a tie the one with more rows, then the last id
                    best = max(idx, key=lambda i: (ms[i]['modified'] or '', ms[i]['rows'] or 0, ms[i]['table_id']))
                    for i in idx:
                        files[i]['kept'] = i == best
            out.append({'period': period, 'cause': 'overlap' if any(not f['kept'] for f in files) else 'separate', 'files': files})
        self.dup_groups[sid] = out
        return out

    def target(self, id_):
        """Resolves a series key or a table id to a dict: kind, view, cols [(name, type)], has_total, org, title, members, source, caveat inputs."""
        id_ = (id_ or '').strip()
        if SERIES_KEY.fullmatch(id_.lower()):
            try:
                s = self.series_row(id_.lower())
            except ApiError:
                raise Refusal('unknown_id', 'unknown series %s' % id_, ('call find_data for ids', 'apelează find_data pentru id-uri'))
            view, cols = self.series_view(s['series_id'])
            mem = self.series_members(s['series_id'])
            a = self.cat("select avg((tc.tier = 'A')::int) as a, mode(tc.kind) as kind from en.series_members m left join en.table_class tc on tc.table_id = m.table_id "
                         "where m.series_id=? and m.duplicate_of is null", [s['series_id']])[0]
            return {'tier': 'A' if (a['a'] or 0) >= 0.8 else 'B', 'kind': a['kind'], 'type': 'series', 'id': s['series_id'], 'view': view, 'cols': list(cols), 'has_total': any(c[0] == '_total' for c in cols),
                    'title': s['title'], 'org': s['org_title'], 'series': s, 'members': mem, 'issues': [i for m in mem for i in (m['issues'] or [])]}
        if not re.fullmatch(r'[0-9a-f-]{36}/\d+/\d+', id_):
            raise Refusal('unknown_id', 'unknown id %r' % id_[:60], ('an id is a series key (10 hex characters) or a table id (resource/sheet/table); call find_data for ids', 'un id este o cheie de serie (10 caractere hex) sau un id de tabel (resursă/foaie/tabel); apelează find_data pentru id-uri'))
        try:
            t = self.table_row(id_)
        except ApiError:
            raise Refusal('unknown_id', 'unknown table %s' % id_, ('call find_data for ids', 'apelează find_data pentru id-uri'))
        view = view_name(id_)
        cols = [(c['name'], c['type']) for c in self.cat('select name, type from cat.columns where table_id=? order by position', [id_])]
        has_total = self.has_total(view)
        if has_total:
            cols.append(('_total', 'BOOLEAN'))
        return {'type': 'table', 'tier': t['tier'], 'kind': t['kind'], 'id': id_, 'view': view, 'cols': cols, 'has_total': has_total, 'title': t['ds_title'], 'org': t['org_title'], 'table': t,
                'issues': list(t['issues'] or [])}

    @staticmethod
    def near(name, names):
        return difflib.get_close_matches(name, list(names), n=5, cutoff=0.5)

    def need_col(self, tg, name):
        if name not in dict(tg['cols']):
            near = self.near(str(name), [c[0] for c in tg['cols']])
            raise Refusal('unknown_column', 'unknown column %r' % str(name)[:60],
                          ('call describe for the column names' + ('; close names: %s' % ', '.join(near) if near else ''),
                           'apelează describe pentru numele coloanelor' + ('; nume apropiate: %s' % ', '.join(near) if near else '')))

    def source_block(self, tg, members=None):
        if tg['type'] == 'table':
            t = tg['table']
            return {'organization': t['org_title'], 'dataset': t['ds_title'], 'dataset_url': '%s/dataset/%s' % (PORTAL, t['ds_name']) if t['ds_name'] else None,
                    'resource_url': t['res_url'], 'licence': t['license_title'], 'parsed_at': t['parsed_at'], 'parser_version': t['parser_version'], 'confidence': t['confidence']}
        members = tg['members'] if members is None else members
        seen = {}
        for m in members:
            if m['dataset_name'] and m['dataset_name'] not in seen:
                seen[m['dataset_name']] = m['dataset']
        lic = self.cat('select distinct d.license_title as l from en.series_members m join cat.tables t on t.table_id=m.table_id '
                       'join cat.resources r on r.resource_id=t.resource_id join ds d on d.id=r.package_id where m.series_id=?', [tg['id']])
        return {'organization': tg['org'], 'datasets': len(seen), 'files': len(members),
                'dataset_list': [{'title': v, 'url': '%s/dataset/%s' % (PORTAL, k)} for k, v in list(seen.items())[:5]],
                'licences': sorted(x['l'] for x in lic if x['l'])}

    def caveats(self, tg, lang):
        cav = []
        tier = tg['tier']
        if tg['type'] == 'table':
            if tg['table']['confidence'] < 0.9:
                cav.append(tr(lang, 'parser confidence %.2f: check the header against the file' % tg['table']['confidence'],
                              'încrederea parserului %.2f: verifică antetul în fișier' % tg['table']['confidence']))
            for i in sorted(set(tg['issues']) - {'totals_row'}):      # `totals_row` is explained in the query answer
                cav.append('issue: %s' % i)
        else:
            s = tg['series']
            if s['dup_periods']:
                cav.append(tr(lang, '%d files share a period with another file (see duplicate_period_groups in describe): query keeps the newest file where the rows overlap' % s['dup_periods'],
                              '%d fișiere au aceeași perioadă ca alt fișier (vezi duplicate_period_groups în describe): query păstrează cel mai nou fișier când rândurile se suprapun' % s['dup_periods']))
            if s['dup_content']:
                cav.append(tr(lang, '%d files with the same rows as an older file are left out' % s['dup_content'], '%d fișiere cu aceleași rânduri ca unul mai vechi sunt omise' % s['dup_content']))
            if s['repeated']:
                cav.append(tr(lang, '%d files repeat the rows of an earlier period (the publisher may have copied a file)' % s['repeated'],
                              '%d fișiere repetă rândurile unei perioade anterioare (editorul poate să fi copiat un fișier)' % s['repeated']))
            if s['weak_members']:
                cav.append(tr(lang, '%d periods are a weak guess (the file date)' % s['weak_members'], '%d perioade sunt estimate slab (data fișierului)' % s['weak_members']))
            if s['cols_added'] or s['cols_removed'] or s['cols_renamed']:
                cav.append(tr(lang, 'the columns changed between files: %d added, %d removed, %d renamed' % (s['cols_added'], s['cols_removed'], s['cols_renamed']),
                              'coloanele s-au schimbat între fișiere: %d adăugate, %d eliminate, %d redenumite' % (s['cols_added'], s['cols_removed'], s['cols_renamed'])))
        if tier and tier != 'A':
            cav.insert(0, tr(lang, 'tier %s: not checked, compare with the file' % tier, 'nivel %s: neverificat, compară cu fișierul' % tier))
        return cav

    def cite(self, tg, lang, members=None):
        src = self.source_block(tg, members)
        if tg['type'] == 'table':
            return cite_table(lang, src['organization'], src['dataset'], src['resource_url'] or src['dataset_url'], src['licence'])
        return cite_series(lang, src['organization'], tg['title'], src['datasets'], src['dataset_list'], src['licences'])

    @staticmethod
    def clip(v):
        return v[:CELL_CHARS] + '…' if isinstance(v, str) and len(v) > CELL_CHARS else v

    def describe_columns(self, tg, lang):
        """The short form of describe (P12b3): the names, types and units of the columns, with the caveats and the citation."""
        t = tg['table'] if tg['type'] == 'table' else None
        if t:
            src = {c['name']: c['source_text'] for c in self.cat('select name, source_text from cat.columns where table_id=?', [tg['id']])}
            rows = t['data_rows']
        else:
            src = {}
            for c in self.cat('select canonical, any_value(source_name) as s from en.series_columns where series_id=? group by 1', [tg['id']]):
                src[c['canonical']] = c['s']
            rows = self.cat("select sum(t.data_rows) as n from en.series_members m join cat.tables t on t.table_id = m.table_id where m.series_id=? and m.duplicate_of is null", [tg['id']])[0]['n']
        rep_tid = tg['id'] if t else self.latest_member([tg['id']]).get(tg['id'])
        cx = self.contexts([rep_tid]).get(rep_tid) or {}
        columns = []
        for n, ty in tg['cols']:
            c = {'name': n, 'type': ty, 'source_header': src.get(n)}
            c['unit'] = self.unit_of(c, cx, lang)[0]
            columns.append({'name': n, 'type': ty, 'unit': c['unit']})
        self.annotate_keys(tg, columns)
        return {'id': tg['id'], 'type': tg['type'], 'title': tg['title'], 'organization': tg['org'], 'sql_view': tg['view'], 'kind': tg['kind'], 'tier': tg['tier'], 'rows': rows,
                **({'register': True} if tg['type'] == 'series' and tg['id'] in self.registers else {}), 'columns': columns, 'detail': 'columns', 'caveats': self.caveats(tg, lang), 'citation': self.cite(tg, lang),
                'note': tr(lang, 'Short form. Call describe with detail="full" for sample rows, examples, periods and context.', 'Formă scurtă. Apelează describe cu detail="full" pentru rânduri-eșantion, exemple, perioade și context.')}

    def describe(self, id, lang='ro', detail='full'):
        if detail not in ('full', 'columns'):
            raise Refusal('bad_argument', 'detail must be full or columns', ('use detail="full" (the default) or "columns" (names, types and units only)', 'folosește detail="full" (implicit) sau "columns" (doar nume, tipuri și unități)'))
        tg = self.target(id)
        if detail == 'columns':
            return self.describe_columns(tg, lang)
        view, cols = tg['view'], tg['cols']
        no_total = ' where not coalesce("_total", false)' if tg['has_total'] else ''
        names, sample, _ = self.run('select * from %s%s limit 2000' % (view, no_total), (), 2000)
        ex = {n: [] for n in names}
        for row in sample:
            for n, v in zip(names, row):
                if v is not None and len(ex[n]) < 3 and self.clip(v) not in ex[n]:
                    ex[n].append(self.clip(v))
        out = {'id': tg['id'], 'type': tg['type'], 'title': tg['title'], 'organization': tg['org'], 'sql_view': tg['view']}
        if tg['type'] == 'table':
            t = tg['table']
            meta = {c['name']: c for c in self.cat('select name, source_text, %s as format, empty_share from cat.columns where table_id=?' % ('format' if self.col_format else 'null'), [tg['id']])}
            columns = [{'name': n, 'type': ty, 'source_header': meta.get(n, {}).get('source_text'), 'number_format': meta.get(n, {}).get('format') or None,
                        'empty_share': meta.get(n, {}).get('empty_share'), 'examples': ex.get(n, [])} for n, ty in cols]
            out.update({'kind': t['kind'], 'tier': t['tier'], 'confidence': t['confidence'], 'rows': t['data_rows'], 'sheet': t['sheet_name'],
                        'series_id': t['series_id'], 'notes': t['notes'] or None})
        else:
            s = tg['series']
            cnt = self.run('select count(*)' + ''.join(', count(%s)' % qid(n) for n, _ in cols[:80]) + ' from %s%s' % (view, no_total))[1][0]
            share = {n: round(1 - cnt[i + 1] / cnt[0], 3) if cnt[0] else None for i, (n, _) in enumerate(cols[:80])}
            src_names = {}
            for c in self.cat('select canonical, any_value(source_name) as s from en.series_columns where series_id=? group by 1', [tg['id']]):
                src_names[c['canonical']] = c['s']
            columns = [{'name': n, 'type': ty, 'source_header': src_names.get(n), 'number_format': None, 'empty_share': share.get(n), 'examples': ex.get(n, [])} for n, ty in cols]
            ms = [m for m in tg['members'] if not m['duplicate_of']]
            per = [m['period'] for m in ms if m['period']]
            counts = {}
            for x in per:
                counts[x] = counts.get(x, 0) + 1
            gaps, gaps_n = None, None
            if per and all(re.fullmatch(r'\d{4}-\d{2}', x) for x in per):      # monthly periods: list the missing months
                a, b = min(per), max(per)
                y, mth = int(a[:4]), int(a[5:])
                missing = []
                while '%04d-%02d' % (y, mth) <= b:
                    k = '%04d-%02d' % (y, mth)
                    if k not in counts:
                        missing.append(k)
                    mth += 1
                    if mth > 12:
                        y, mth = y + 1, 1
                gaps, gaps_n = missing[:24], len(missing)
            out.update({'kind': tg['kind'], 'tier': tg['tier'],
                        'rows': self.run('select count(*) from %s%s' % (view, no_total))[1][0][0], 'files': s['members'],
                        'periods': {'first': s['first_period'], 'last': s['last_period'], 'count': len(counts), 'gaps': gaps, 'gaps_count': gaps_n,
                                    'gaps_note': None if gaps is not None else tr(lang, 'gaps are computed for monthly periods only', 'golurile se calculează doar pentru perioade lunare')},
                        'duplicate_periods': sorted(k for k, v in counts.items() if v > 1)[:10], 'duplicate_periods_count': s['dup_periods'],
                        'duplicate_content': s['dup_content'], 'repeated_content': s['repeated'], 'weak_period_files': s['weak_members']})
        rep_tid = tg['id'] if tg['type'] == 'table' else self.latest_member([tg['id']]).get(tg['id'])
        cx = self.contexts([rep_tid]).get(rep_tid) or {}
        out['context'] = self.context_text(cx)
        for c in columns:
            c['unit'], c['unit_source'], c['unit_note'] = self.unit_of(c, cx, lang)
        self.annotate_keys(tg, columns, codes=True)
        if tg['type'] == 'series' and tg['series']['dup_periods']:
            groups = self.period_groups(tg['id'])
            out['duplicate_period_groups'] = {'count': len(groups), 'same_file': sum(g['cause'] == 'same_file' for g in groups),
                                              'overlap': sum(g['cause'] == 'overlap' for g in groups), 'separate': sum(g['cause'] == 'separate' for g in groups),
                                              'files_left_out_by_default': sum(not f['kept'] for g in groups for f in g['files']),
                                              'examples': [g for g in groups if g['cause'] != 'same_file'][:6],
                                              'note': tr(lang, 'same_file: tables of one file, all kept. overlap: files with the same rows, query uses the newest. separate: files with other rows (other lists), all kept; the column table_id names the file.',
                                                         'same_file: tabele ale aceluiași fișier, toate păstrate. overlap: fișiere cu aceleași rânduri, query folosește cel mai nou. separate: fișiere cu alte rânduri (alte liste), toate păstrate; coloana table_id numește fișierul.')}
        out['columns'] = columns
        if tg['type'] == 'series' and tg['id'] in self.registers:
            out['register'] = True
            out['register_note'] = self.register_note(tg, lang, next((m for m in tg['members'] if m['table_id'] == self.register_file(tg)), None))
        out['sample_rows'] = [[self.clip(v) for v in r] for r in sample[:5]]
        out['sample_columns'] = names
        out['totals_rows'] = tr(lang, 'Rows marked as totals are left out of the sample rows and of the examples; query excludes them by default.',
                                'Rândurile marcate ca total sunt omise din rândurile-eșantion și din exemple; query le exclude implicit.') if tg['has_total'] else None
        out['caveats'] = self.caveats(tg, lang)
        out['source'] = self.source_block(tg)
        out['citation'] = self.cite(tg, lang)
        return out

    def unit_of(self, col, cx, lang):
        """The unit of a column: from its header text, else (numeric columns only) from the title rows or the dataset description. Returns (unit, where, note)."""
        def find(text):
            t = strip_text(text)
            for rx, unit in UNITS:
                if rx.search(t):
                    return unit
        u = find((col.get('source_header') or '') + ' ' + col['name'].replace('_', ' '))
        if u:
            return u, 'header', None
        if col['type'] in ('BIGINT', 'DOUBLE'):
            for key, label in (('notes', 'title rows'), ('ds_notes', 'dataset description')):
                u = find(cx.get(key) or '')
                if u:
                    return u, label, tr(lang, 'from the %s, not from the column header: check it' % label, 'din %s, nu din antetul coloanei: verifică' % ('titlu' if key == 'notes' else 'descrierea setului'))
            if col['name'] in ('cui', 'cnp', 'cod', 'an', 'anul', 'id', 'nr_crt', 'siruta', 'cod_siruta'):      # an identifier or a year has no unit
                return None, None, None
            return None, None, tr(lang, 'the source gives no unit', 'unitatea nu este dată în sursă')
        return None, None, None

    def register_file(self, tg):
        """The table id of the newest file of a register series (a full list at each date), else None (P12b4)."""
        if tg['type'] != 'series' or tg['id'] not in self.registers:
            return None
        return self.latest_member([tg['id']]).get(tg['id'])

    def register_note(self, tg, lang, newest):
        per = (newest or {}).get('period') or '?'
        return tr(lang, 'This series is a register: each file is a full list at its date, and the files share most rows. With no period, the answer uses the newest file only (period %s, file %s). '
                        'Set period_from and period_to to read other dates, or members="all" to read every file (rows repeat).' % (per, (newest or {}).get('table_id')),
                  'Seria este un registru: fiecare fișier este o listă completă la data lui, iar fișierele au multe rânduri comune. Fără perioadă, răspunsul folosește numai cel mai nou fișier (perioada %s, fișierul %s). '
                  'Dă period_from și period_to pentru alte date sau members="all" pentru toate fișierele (rândurile se repetă).' % (per, (newest or {}).get('table_id')))

    def mcp_values(self, id, column, q='', limit=50, lang='ro'):
        tg = self.target(id)
        self.need_col(tg, column)
        if not 1 <= limit <= 200:
            raise Refusal('bad_argument', 'limit must be 1..200', ('use a limit from 1 to 200', 'folosește o limită de la 1 la 200'))
        extra = 'not coalesce("_total", false)' if tg['has_total'] else None
        reg_file = self.register_file(tg)
        if reg_file:
            extra = (extra + ' and ' if extra else '') + "table_id = '%s'" % reg_file.replace("'", "''")
        out = self._values(tg['view'], dict(tg['cols'])[column], column, q or None, limit, extra)
        if reg_file:
            out['register'] = True
            out['register_note'] = self.register_note(tg, lang, next((m for m in tg['members'] if m['table_id'] == reg_file), None))
        codes, kinds = {}, sorted(k for (c, k) in self.key_cols(tg) if c == column)
        if kinds:                   # a key column: the code of each raw value (P10e2)
            members = self.key_cols(tg)[(column, kinds[0])]
            for r in self.cat('select table_id, "column" as col, raw, value from ky.key_values where key=? and list_contains(?, table_id)', [kinds[0], list(members)]):
                if members[r['table_id']][0] == r['col']:
                    codes.setdefault(r['raw'], r['value'])
            out['key'] = kinds[0]
        out['values'] = [dict({'value': self.clip(v['value']), 'count': v['count']}, **({'code': codes.get(str(v['value']))} if kinds else {})) for v in out['values']]
        if tg['has_total']:       # values that occur in totals rows only (P12b3): a category such as "Total ..." in a long-format table
            col = qid(column)
            w, p = ['%s is not null' % col], []
            if q:
                w.append('contains(strip_accents(lower(cast(%s as varchar))), strip_accents(lower(?)))' % col)
                p.append(q)
            try:
                only = self.run('select %s, count(*) from %s where coalesce("_total", false) and %s and %s not in (select distinct %s from %s where not coalesce("_total", false) and %s is not null) '
                                'group by 1 order by 2 desc, 1 limit 20' % (col, tg['view'], ' and '.join(w), col, col, tg['view'], col), p)[1]
            except ApiError:
                only = []
            if only:
                out['values_in_totals_rows'] = [{'value': self.clip(v), 'count': n} for v, n in only]
                out['totals_values_note'] = tr(lang, 'These values occur only in rows marked as totals, so query leaves them out by default. Use totals="include" or "only" to read them.',
                                               'Aceste valori apar numai în rânduri marcate ca total, deci query le omite implicit. Folosește totals="include" sau "only" ca să le citești.')
        out.update({'id': tg['id'], 'totals_rows': tr(lang, 'Rows marked as totals are not counted.', 'Rândurile marcate ca total nu sunt numărate.') if tg['has_total'] else None,
                    'source': self.source_block(tg), 'citation': self.cite(tg, lang)})
        return out

    def mcp_query(self, id, filters=None, period_from='', period_to='', group_by=None, aggregates=None, sort=None, limit=50, totals='exclude', columns=None, members='default', lang='ro', file='', having=None, county='', cui='', siruta='', key_column=''):
        tg = self.target(id)
        cols = dict(tg['cols'])
        if totals not in ('exclude', 'include', 'only'):
            raise Refusal('bad_argument', 'totals must be exclude, include or only', ('use totals="exclude" (the default)', 'folosește totals="exclude" (implicit)'))
        if not isinstance(limit, int) or not 1 <= limit <= 200:
            raise Refusal('bad_argument', 'limit must be 1..200', ('use a limit from 1 to 200', 'folosește o limită de la 1 la 200'))
        sqlop = {'eq': '=', 'ne': '<>', 'gt': '>', 'ge': '>=', 'lt': '<', 'le': '<='}
        w, p, applied = [], [], []

        def conv(col, v):
            ty = cols[col]
            try:
                if ty == 'BIGINT':
                    if isinstance(v, float) and v != int(v):
                        raise ValueError
                    return int(v)
                if ty == 'DOUBLE':
                    return float(v)
                if ty == 'BOOLEAN':
                    return v if isinstance(v, bool) else {'true': True, 'false': False}[str(v).lower()]
            except (ValueError, KeyError, TypeError):
                raise Refusal('bad_value', 'value %r does not fit the %s column %s' % (v, ty, col), ('call column_values or describe for the type and values', 'apelează column_values sau describe pentru tip și valori'))
            return str(v)
        for f in filters or []:
            if not isinstance(f, dict) or 'column' not in f:
                raise Refusal('bad_argument', 'a filter is an object with column, op and value', ('for example {"column": "judet", "op": "eq", "value": "Cluj"}', 'de exemplu {"column": "judet", "op": "eq", "value": "Cluj"}'))
            col, op, val = f['column'], f.get('op', 'eq'), f.get('value')
            self.need_col(tg, col)
            if op not in sqlop and op not in ('contains', 'in'):
                raise Refusal('unknown_op', 'unknown op %r' % str(op)[:30], ('use one of: eq ne contains gt ge lt le in', 'folosește una din: eq ne contains gt ge lt le in'))
            text = cols[col] == 'VARCHAR'          # a text column compares folded: case, accents and the space at the ends do not count (P12b4)
            fc = 'trim(strip_accents(lower(%s)))' % qid(col)
            n0, p0 = len(w), len(p)
            if op == 'contains':
                w.append('contains(strip_accents(lower(cast(%s as varchar))), strip_accents(lower(?)))' % qid(col))
                p.append(str(val))
            elif op == 'in':
                if not isinstance(val, list) or not val:
                    raise Refusal('bad_value', 'op "in" needs a non-empty list as value', ('for example {"column": "judet", "op": "in", "value": ["Cluj", "Iași"]}', 'de exemplu {"column": "judet", "op": "in", "value": ["Cluj", "Iași"]}'))
                w.append('%s in (%s)' % (fc if text else qid(col), ','.join('?' * len(val))))
                p += [fold(x) if text else conv(col, x) for x in val]
            else:
                w.append('%s %s ?' % (fc if text else qid(col), sqlop[op]))
                p.append(fold(val) if text else conv(col, val))
            applied.append({'column': col, 'op': op, 'value': val})
            if text and op in ('eq', 'in', 'contains'):
                raw = self.run('select distinct %s from %s where %s limit 11' % (qid(col), tg['view'], w[n0]), p[p0:], 10)[1]
                applied[-1]['matched_values'] = [self.clip(r[0]) for r in raw]
        key_cav = []
        for kind, v in (('county', county), ('cui', cui), ('siruta', siruta)):         # key filters: the raw values of keys.duckdb in the key column (P10e2)
            if v not in ('', None):
                value = self.key_value(kind, v)
                ksql, kp, kapplied, kc = self.key_filter(tg, kind, value, str(key_column or ''), lang)
                w.append(ksql)
                p += kp
                applied.append(kapplied)
                key_cav += kc
        if period_from or period_to:
            if tg['type'] != 'series':
                raise Refusal('no_period', 'a table has no period column', ('use filters on a date column, or query a series', 'folosește filtre pe o coloană de dată sau interoghează o serie'))
            for bound, op in ((period_from, 'ge'), (period_to, 'le')):
                if bound:
                    applied.append({'column': 'period', 'op': op, 'value': str(bound)})
            pers = sorted({m['period'] for m in tg['members'] if m['period'] and not m['duplicate_of'] and period_in(m['period'], str(period_from or ''), str(period_to or ''))})      # a month matches its quarter and its year (P12b4)
            w.append('period in (%s)' % ','.join('?' * len(pers)) if pers else 'false')
            p += pers
        left, separate = [], 0
        if members not in ('default', 'all'):
            raise Refusal('bad_argument', 'members must be default or all', ('use members="default" (the newest file where files of one period overlap) or "all"', 'folosește members="default" (cel mai nou fișier când fișierele aceleiași perioade se suprapun) sau "all"'))
        one_file, cav_reg = None, None
        reg_file = self.register_file(tg) if (members == 'default' and not file and not period_from and not period_to) else None      # a register without a period: the newest file (P12b4)
        if file:
            if tg['type'] != 'series':
                raise Refusal('bad_argument', 'file is for a series', ('give the table id of a member file of a series; for a table, use no file', 'dă id-ul de tabel al unui fișier din serie; pentru un tabel nu folosi file'))
            one_file = next((m for m in tg['members'] if m['table_id'] == str(file).strip() and not m['duplicate_of']), None)
            if not one_file:
                raise Refusal('unknown_file', 'file %r is not a file of this series' % str(file)[:60], ('use a table id from matching_files in find_data, or from the members in describe', 'folosește un id de tabel din matching_files (find_data) sau din fișierele listate de describe'))
            w.append('table_id = ?')
            p.append(one_file['table_id'])
            applied.append({'column': 'table_id', 'op': 'eq', 'value': one_file['table_id']})
        elif reg_file:
            newest = next((m for m in tg['members'] if m['table_id'] == reg_file), None)
            w.append('table_id = ?')
            p.append(reg_file)
            cav_reg = self.register_note(tg, lang, newest)
        elif tg['type'] == 'series' and tg['series']['dup_periods']:
            lo, hi = str(period_from or ''), str(period_to or '')
            in_range = lambda per: period_in(per, lo, hi)
            groups = [g for g in self.period_groups(tg['id']) if in_range(g['period'])]
            left = [f['table_id'] for g in groups if g['cause'] == 'overlap' for f in g['files'] if not f['kept']]
            separate = sum(1 for g in groups if g['cause'] == 'separate')
            if left and members == 'default':
                w.append('table_id not in (%s)' % ','.join('?' * len(left)))
                p += left
        gb = list(group_by or [])
        for g in gb:
            self.need_col(tg, g)
        aggs, alias = [], []
        for a in aggregates or []:
            fn, col = (a.get('fn') or '').lower(), a.get('column') or '*'
            if fn not in ('count', 'count_distinct', 'sum', 'avg', 'min', 'max'):
                raise Refusal('unknown_function', 'unknown function %r' % fn[:30], ('use one of: count count_distinct sum avg min max', 'folosește una din: count count_distinct sum avg min max'))
            if col == '*' and fn != 'count':
                raise Refusal('bad_argument', '%s needs a column' % fn, ('name the column to %s' % fn, 'numește coloana pentru %s' % fn))
            if col != '*':
                self.need_col(tg, col)
            if fn in ('sum', 'avg') and cols.get(col) not in ('BIGINT', 'DOUBLE'):
                ambiguous = 'ambiguous_number' in tg['issues']
                raise Refusal('ambiguous_number' if ambiguous else 'not_numeric',
                              'column %s is %s%s: %s is not safe' % (col, cols[col], ' and the table has ambiguous numbers (comma or point)' if ambiguous else '', fn),
                              ('call column_values to see the values; use count, min or max, or run_sql with your own cast after you check the file',
                               'apelează column_values pentru valori; folosește count, min sau max, sau run_sql cu propria conversie după ce verifici fișierul'))
            name = fn if col == '*' else '%s_%s' % (fn, col)
            while name in alias or name in cols:
                name += '_'
            alias.append(name)
            aggs.append(('count(distinct %s)' % qid(col) if fn == 'count_distinct' else '%s(%s)' % (fn, '*' if col == '*' else qid(col))) + ' as %s' % qid(name))
        if gb and not aggs:
            aggs, alias = ['count(*) as "count"'], ['count']
        agg_mode = bool(aggs)
        hv, hp = [], []                # having: filters on the names of the aggregates and the group columns (P12b4)
        if having:
            if not agg_mode:
                raise Refusal('bad_argument', 'having needs aggregates or group_by', ('add aggregates, for example [{"fn": "count"}], or use filters', 'adaugă agregate, de exemplu [{"fn": "count"}], sau folosește filters'))
            known = set(alias) | set(gb)
            for f in having:
                if not isinstance(f, dict) or 'column' not in f:
                    raise Refusal('bad_argument', 'a having filter is an object with column, op and value', ('for example {"column": "count", "op": "gt", "value": 1}', 'de exemplu {"column": "count", "op": "gt", "value": 1}'))
                hc, op, val = f['column'], f.get('op', 'eq'), f.get('value')
                if hc not in known:
                    raise Refusal('unknown_column', 'having names %r, which is no aggregate or group column' % str(hc)[:60], ('use one of: %s' % ', '.join(sorted(known)), 'folosește una din: %s' % ', '.join(sorted(known))))
                if op not in sqlop and op != 'in':
                    raise Refusal('unknown_op', 'unknown op %r in having' % str(op)[:30], ('use one of: eq ne gt ge lt le in', 'folosește una din: eq ne gt ge lt le in'))
                num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else (conv(hc, v) if hc in cols else float(v))
                try:
                    if op == 'in':
                        if not isinstance(val, list) or not val:
                            raise ValueError
                        hv.append('%s in (%s)' % (qid(hc), ','.join('?' * len(val))))
                        hp += [num(x) for x in val]
                    else:
                        hv.append('%s %s ?' % (qid(hc), sqlop[op]))
                        hp.append(num(val))
                except (ValueError, TypeError):
                    raise Refusal('bad_value', 'bad value for having on %s' % hc, ('give a number (or a list for "in")', 'dă un număr (sau o listă pentru „in”)'))
                applied.append({'column': hc, 'op': op, 'value': val, 'having': True})
        if not agg_mode and columns:
            for c in columns:
                self.need_col(tg, c)
        tclause = None
        if tg['has_total'] and totals != 'include':
            tclause = 'coalesce("_total", false)' if totals == 'only' else 'not coalesce("_total", false)'
        elif totals == 'only':
            tclause = 'false'
        where = ' where ' + ' and '.join(w + ([tclause] if tclause else [])) if w or tclause else ''
        if agg_mode:
            select = ', '.join([qid(g) for g in gb] + aggs)
            tail = ((' group by ' + ', '.join(qid(g) for g in gb)) if gb else '') + ((' having ' + ' and '.join(hv)) if hv else '')
        else:
            sel = columns or [c for c, _ in tg['cols'] if not (c == '_total' and totals == 'exclude')]
            select, tail = ', '.join(qid(c) for c in sel), ''
        order = []
        allowed = set(gb) | set(alias) if agg_mode else set(cols)
        sort_l = [x.strip() for x in sort.split(',')] if isinstance(sort, str) else list(sort or [])
        for sx in sort_l:
            if not sx:
                continue
            c = sx.lstrip('-')
            if c not in allowed:
                near = self.near(c, sorted(allowed))
                raise Refusal('unknown_column', 'cannot sort by %r' % c[:60], (('in a grouped query sort by a group column or an aggregate name (%s)' % ', '.join(sorted(allowed)[:12]) if agg_mode
                                                                           else 'call describe for the column names') + ('; close names: %s' % ', '.join(near) if near else ''),
                                                                          ('într-o interogare grupată sortează după o coloană de grup sau un nume de agregat (%s)' % ', '.join(sorted(allowed)[:12]) if agg_mode
                                                                           else 'apelează describe pentru numele coloanelor') + ('; nume apropiate: %s' % ', '.join(near) if near else '')))
            order.append(qid(c) + (' desc' if sx.startswith('-') else ''))
        if agg_mode and gb and not order:
            order = [qid(alias[0]) + ' desc'] + [qid(g) for g in gb]
        orderby = ' order by ' + ', '.join(order) if order else ''
        base = 'select %s from %s%s%s' % (select, tg['view'], where, tail)
        names, rows, trunc = self.run(base + orderby + ' limit %d' % (limit + 1), p + hp, limit)
        if agg_mode and not gb:
            count = 1
        elif agg_mode:
            count = self.run('select count(*) from (%s)' % base, p + hp)[1][0][0]
        else:
            count = self.run('select count(*) from %s%s' % (tg['view'], where), p)[1][0][0]
        cav = self.caveats(tg, lang)
        src_members = None
        if one_file:
            src_members = [one_file]
        elif reg_file:
            src_members = [m for m in tg['members'] if m['table_id'] == reg_file]
        elif tg['type'] == 'series' and (period_from or period_to):
            src_members = [m for m in tg['members'] if not m['duplicate_of'] and period_in(m['period'], str(period_from or ''), str(period_to or ''))]
        if left and members == 'default':
            src_members = [m for m in (src_members if src_members is not None else tg['members']) if m['table_id'] not in set(left)]
        out = {'id': tg['id'], 'columns': names, 'rows': [[self.clip(v) for v in r] for r in rows], 'row_count': count, 'truncated': trunc,
               'filters_applied': applied, 'group_by': gb, 'totals': totals}
        if cav_reg:
            cav.insert(0, cav_reg)
            out['register'] = True
        if tg['type'] == 'series' and tg['series']['dup_periods'] and not one_file and not reg_file:
            out['members'] = members
            out['files_left_out'] = len(left) if members == 'default' else 0
            if left and members == 'default':
                cav.append(tr(lang, '%d files are left out: they share a period with a newer file and most rows are the same. Use members="all" to keep them.' % len(left),
                              '%d fișiere sunt omise: au aceeași perioadă ca un fișier mai nou și majoritatea rândurilor sunt aceleași. Folosește members="all" ca să le păstrezi.' % len(left)))
            if separate:
                cav.append(tr(lang, 'Periods with several files that have separate rows (other lists in the same series): %d. The answer covers all of them; the column table_id names the file, and describe lists them.' % separate,
                              'Perioade cu mai multe fișiere cu rânduri separate (alte liste din aceeași serie): %d. Răspunsul le acoperă pe toate; coloana table_id numește fișierul, iar describe le listează.' % separate))
        if tg['has_total']:
            if totals == 'exclude':
                n = self.run('select count(*) from %s%s' % (tg['view'], ' where ' + ' and '.join(w + ['coalesce("_total", false)']) if w else ' where coalesce("_total", false)'), p)[1][0][0]
                out['totals_rows_excluded'] = n
                if n and (count if not agg_mode else self.run('select count(*) from %s%s' % (tg['view'], ' where ' + ' and '.join(w + ['not coalesce("_total", false)']) if w else ' where not coalesce("_total", false)'), p)[1][0][0]) == 0:
                    out['only_totals_rows_match'] = n
                    cav.insert(0, tr(lang, 'No data row matches, but %d rows marked as totals do. A category such as "Total ..." is a totals row. Call again with totals="include" to read them.' % n,
                                     'Niciun rând de date nu se potrivește, dar %d rânduri marcate ca total se potrivesc. O categorie de tip „Total ...” este un rând de total. Apelează din nou cu totals="include" ca să le citești.' % n))
                cav.append(tr(lang, 'Rows marked as totals are excluded (%d rows match your filters). Use totals="include" to keep them.' % n,
                              'Rândurile marcate ca total sunt excluse (%d rânduri potrivite). Folosește totals="include" ca să le păstrezi.' % n))
            elif totals == 'include':
                cav.append(tr(lang, 'Totals rows are included: do not add them to the data rows.', 'Rândurile de total sunt incluse: nu le aduna cu rândurile de date.'))
        money = [c for c in cols if re.fullmatch(r'(moneda|valuta|currency)\w*', c)]
        if money and any(x.startswith(('sum', 'avg')) for x in alias) and not set(money) & (set(gb) | {f['column'] for f in applied}):
            cav.append(tr(lang, 'The data has the currency column %s and the query neither filters nor groups by it: the sum can mix currencies (for example RON and EUR).' % ', '.join(money),
                          'Datele au coloana de monedă %s, iar interogarea nu o filtrează și nu grupează după ea: suma poate amesteca monede (de exemplu RON și EUR).' % ', '.join(money)))
        if count == 0 and applied:
            cav.append(tr(lang, 'No row matches. Call column_values to get the exact values of a filter column.', 'Niciun rând nu se potrivește. Apelează column_values pentru valorile exacte ale coloanei de filtru.'))
        cav += key_cav
        out['caveats'] = cav
        out['source'] = self.source_block(tg, src_members)
        out['citation'] = self.cite(tg, lang, src_members)
        return out

    def mcp_sql(self, sql, lang='ro'):
        try:
            out = self.run_sql(sql)
        except ApiError as e:
            if e.status == 429:
                raise
            raise Refusal('sql_error', e.message, ('only one SELECT over the views t_* and s_*; call describe for the view names (sql_view)', 'un singur SELECT peste vederile t_* și s_*; apelează describe pentru numele vederilor (sql_view)'))
        out['rows'] = [[self.clip(v) for v in r] for r in out['rows']]
        cites = []
        for s in out['source'][:5]:
            if 'series_id' in s:
                cites.append(cite_series(lang, s.get('organization'), s.get('dataset'), s.get('datasets'),
                                         [{'title': None, 'url': u} for u in s.get('dataset_urls', [])[:5]], s.get('licences')))
            else:
                cites.append(cite_table(lang, s.get('organization'), s.get('dataset'), s.get('resource_url') or s.get('dataset_url'), s.get('licence')))
        out['citation'] = ' '.join(cites)
        out['totals_rows'] = tr(lang, 'Raw SQL includes the rows marked as totals: add "where not _total" when a view has the column _total.',
                                'SQL brut include rândurile marcate ca total: adaugă „where not _total” când vederea are coloana _total.')
        return out


# ---------------------------------------------------------------- MCP
class Refusal(Exception):
    """A tool refuses a request: a code, a reason and a recovery hint."""
    def __init__(self, code, reason, hint):
        """reason and hint are a text (English) or a pair (English, Romanian); `text(lang)` picks one."""
        super().__init__(reason if isinstance(reason, str) else reason[0])
        self.code, self.reason, self.hint = code, reason, hint

    def text(self, lang):
        pick = lambda v: v if isinstance(v, str) else (v[0] if lang == 'en' else v[1])
        return pick(self.reason), pick(self.hint)


def tr(lang, en, ro):
    return en if lang == 'en' else ro


def cite_table(lang, org, title, url, lic):
    if lang == 'en':
        return 'Source: data.gov.ro, %s, "%s", %s. Licence: %s.' % (org or 'unknown organization', title or 'untitled', url or 'no URL', lic or 'unknown')
    return 'Sursa: data.gov.ro, %s, „%s”, %s. Licență: %s.' % (org or 'organizație necunoscută', title or 'fără titlu', url or 'fără URL', lic or 'necunoscută')


def cite_series(lang, org, title, n_datasets, datasets, licences):
    parts = ['%s%s' % ('"%s" ' % d['title'] if lang == 'en' and d.get('title') else '„%s” ' % d['title'] if d.get('title') else '', d['url']) for d in datasets[:5]]
    lic = ', '.join(licences or []) or tr(lang, 'unknown', 'necunoscută')
    if lang == 'en':
        return 'Source: data.gov.ro, %s, series "%s" from %d datasets (first %d: %s). Licence: %s.' % (org or 'unknown organization', title, n_datasets or 0, len(parts), '; '.join(parts), lic)
    return 'Sursa: data.gov.ro, %s, seria „%s” din %d seturi de date (primele %d: %s). Licență: %s.' % (org or 'organizație necunoscută', title, n_datasets or 0, len(parts), '; '.join(parts), lic)


def fit(result, limit=MCP_ANSWER_BYTES):
    """Cuts a result until its JSON fits the bound: halves the longest list of data (rows, cards, values), then drops the column examples, then halves the columns."""
    result = jsonable_encoder(result)
    size = lambda x: len(json.dumps(x, ensure_ascii=False))
    while size(result) > limit:
        lists = sorted(((size(result[k]), k) for k in ('rows', 'cards', 'sample_rows', 'values') if isinstance(result.get(k), list) and len(result[k]) > 1), reverse=True)
        if lists:
            k = lists[0][1]
            result[k] = result[k][:(len(result[k]) + 1) // 2]
        elif isinstance(result.get('columns'), list) and result['columns'] and isinstance(result['columns'][0], dict) and any(c.get('examples') for c in result['columns']):
            for c in result['columns']:
                c['examples'] = []
        elif isinstance(result.get('columns'), list) and len(result['columns']) > 1:
            result['columns_total'] = result.get('columns_total', len(result['columns']))
            result['columns'] = result['columns'][:(len(result['columns']) + 1) // 2]
        else:
            break
        result['truncated'] = True
    return result


MCP_INSTRUCTIONS = (
    'Tables that a parser read from the files of data.gov.ro (Romanian open data). Work in this order: '
    '1. find_data: search series (one table over many months) and tables; each card has an id. '
    '2. describe: columns, types, sample rows, caveats. '
    '3. column_values: the exact values of a column, for a filter. '
    '4. query: filters, period range, group_by, aggregates (count count_distinct sum avg min max), having, sort. '
    'Rows marked as totals stay out of a query unless you set totals="include". '
    'find_data shows tier A only (checked tables); set include_unchecked to see tier B, and read its caveats. '
    'A refusal has a code, a reason and a hint: follow the hint, and do not work around it with run_sql. '
    'A missing result can mean that the data is not on data.gov.ro: say so; find_data sets match to weak or none then (see words_missing). '
    'Cards with one title have a subtitle: read it, call describe for the context, then pick one. '
    'A series card lists matching_files: pass one table id as file to query to read that file only. '
    'If query finds only totals rows, it says so: set totals="include". '
    'register: true is a list at each date: with no period, query reads the newest file. '
    'In a series, query uses the newest file where several files of one period overlap (members="all" keeps all). '
    'Cite each number you give: copy the "citation" sentence of the answer. Set lang to "en" for an English sentence. '
    'run_sql is the expert fallback: it includes the totals rows and needs your own care.')


def build_mcp(api, allowed_hosts):
    from typing import Any
    from mcp.server.fastmcp import FastMCP
    from mcp.server.transport_security import TransportSecuritySettings
    hosts = ['127.0.0.1:*', 'localhost:*', '[::1]:*'] + list(allowed_hosts)
    fm = FastMCP('data-gov-ro-tables', stateless_http=True, json_response=True, instructions=MCP_INSTRUCTIONS,
                 transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts,
                                                              allowed_origins=['http://127.0.0.1:*', 'http://localhost:*'] + ['https://%s' % h for h in allowed_hosts]))

    async def call(lang, fn, *a, **k):
        hit = api.mcp_limiter.check(CLIENT.get())
        if hit:
            scope, limit, wait = hit
            return {'refused': True, 'code': 'rate_limit', 'reason': 'rate limit: %d calls per minute%s' % (limit, ' for all clients' if scope == 'global' else ''),
                    'retry_after_seconds': wait,
                    'hint': tr(lang, 'wait %d seconds and call again; this is not an empty result' % wait, 'așteaptă %d secunde și apelează din nou; nu este un rezultat gol' % wait)}

        def work():
            with api.parallel:
                return fn(*a, **k)
        try:
            return fit(await anyio.to_thread.run_sync(work))
        except Refusal as e:
            reason, hint = e.text(lang)
            return {'refused': True, 'code': e.code, 'reason': reason, 'hint': hint}
        except ApiError as e:
            if e.status == 429:
                return {'refused': True, 'code': 'busy', 'reason': e.message, 'retry_after_seconds': e.retry_after,
                        'hint': tr(lang, 'wait %d seconds and call again; this is not an empty result' % e.retry_after, 'așteaptă %d secunde și apelează din nou; nu este un rezultat gol' % e.retry_after)}
            return {'refused': True, 'code': 'error', 'reason': e.message, 'hint': tr(lang, 'check the arguments; call describe for the column names', 'verifică argumentele; apelează describe pentru numele coloanelor')}

    @fm.tool()
    async def find_data(query: str = '', organization: str = '', period: str = '', kind: str = '', include_unchecked: bool = False, limit: int = 10, lang: str = 'ro', county: str = '', cui: str | int = ''):
        """Search series (the same table for many months) and single tables, tier A only. query: words of the topic, Romanian words work best.
        organization: a name or a part of it. period: a year or a month (2025 or 2025-03). kind: data or lookup. include_unchecked: add tier B (not checked).
        organization also takes an acronym (ANPIS, ISC).
        county: a county code or name (CJ, Cluj): keep cards whose table, or a file of the series, has rows for that county. cui: a tax ID (4305857 or RO4305857): keep cards that name that institution. Returns match (good, weak or none), words_found, words_missing, and short cards: id, type (series or table), title, subtitle (what tells cards with one title apart), organization, period range, rows, match, tier, 5 column names; a series card also has matching_files (up to 3 member files with the query words, with their table ids)."""
        return await call(lang, api.find_data, query, organization, period, kind, include_unchecked, limit, lang, county, cui)

    @fm.tool()
    async def describe(id: str, lang: str = 'ro', detail: str = 'full'):
        """One series (id of 10 hex characters) or table (id: resource/sheet/table): columns with type, header text, number format, empty share and examples;
        5 sample rows without totals rows; for a series the periods, gaps and duplicates; kind, tier, caveats, source and a citation sentence.
        detail: full (default) or columns (names, types and units only, a short answer)."""
        return await call(lang, api.describe, id, lang, detail)

    @fm.tool()
    async def column_values(id: str, column: str, q: str = '', limit: int = 50, lang: str = 'ro'):
        """Distinct values of one column with counts (totals rows not counted), so that a filter uses the exact value. q: words inside the value."""
        return await call(lang, api.mcp_values, id, column, q, limit, lang)

    @fm.tool()
    async def query(id: str, filters: list[dict[str, Any]] | None = None, period_from: str = '', period_to: str = '', group_by: list[str] | None = None,
                    aggregates: list[dict[str, str]] | None = None, sort: str = '', limit: int = 50, totals: str = 'exclude', columns: list[str] | None = None,
                    members: str = 'default', lang: str = 'ro', file: str = '', having: list[dict[str, Any]] | None = None,
                    county: str = '', cui: str | int = '', siruta: str | int = '', key_column: str = ''):
        """Structured query on one series or table. filters: [{"column": c, "op": op, "value": v}], op is eq ne contains gt ge lt le in (in takes a list). On a text column eq, in and contains ignore case, accents and the space at the ends; the answer lists the matched_values.
        period_from, period_to: for a series, as 2025 or 2025-03. group_by: column names. aggregates: [{"fn": "sum", "column": c}], fn is count count_distinct sum avg min max (count needs no column; count_distinct counts the distinct values of a column, name count_distinct_<column>);
        having: [{"column": aggregate name or group column, "op": eq ne gt ge lt le in, "value": v}], a filter on the result of the aggregates;
        sum and avg refuse text columns. sort: "col" or "-col", comma separated; in a grouped query use a group column or an aggregate name such as sum_col.
        totals: exclude (default), include or only. columns: the columns of a plain row listing. members: for a series, default keeps the newest file where several files of one period overlap, all keeps every file. file: for a series, the table id of one member file (from matching_files of find_data); the query then reads that file only. county: a county code or name (CJ, Cluj); cui: a tax ID; siruta: a SIRUTA code. Each one filters the key column of the table (in a series, of each file) with all the ways that the file writes the value (CLUJ, Cluj, 12); describe shows the key columns. key_column: the column to use when the table has two columns of one kind. At most 200 rows. The answer has the row count, the filters as applied, caveats, source and citation."""
        return await call(lang, api.mcp_query, id, filters, period_from, period_to, group_by, aggregates, sort, limit, totals, columns, members, lang, file, having, county, cui, siruta, key_column)

    @fm.tool()
    async def run_sql(sql: str, lang: str = 'ro'):
        """Expert fallback: one read-only SELECT over the views t_<resource>_s<sheet>_t<table> (tables) and s_<key> (series); the names are in describe (sql_view).
        Raw SQL includes the rows marked as totals: add "where not _total" when a view has the column _total. At most 1000 rows and 10 seconds."""
        return await call(lang, api.mcp_sql, sql, lang)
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


def create_app(parsed, catalog, allowed_hosts=(), debug=False, rate_limit=MCP_CALLS_PER_MINUTE, global_rate_limit=MCP_GLOBAL_CALLS_PER_MINUTE, memory_limit='1GB', catalog_memory_limit='512MB'):
    import contextlib
    api = Api(parsed, catalog, debug, rate_limit, global_rate_limit, memory_limit, catalog_memory_limit)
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
        return JSONResponse({'error': e.message}, status_code=e.status, headers={'Retry-After': str(e.retry_after)} if e.retry_after else None)

    def limited(request):
        """429 when this client sends too many /sql or row requests. The key is the peer address (uvicorn --proxy-headers sets it)."""
        hit = api.rest_limiter.check(request.client.host if request.client else '-')
        if hit:
            raise ApiError(429, 'rate limit: %d requests per minute for each client' % hit[1], retry_after=hit[2])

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
        limited(request)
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
        limited(request)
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

    @app.get('/v1/keys/county/{code}', tags=['1. Find'], summary='Tables and series that have rows for one county')
    def keys_county(request: Request, code: str = Path(description='A county code or name (CJ, Cluj).', openapi_examples=ex(cluj=('Cluj', 'CJ'), bucharest=('Bucharest', 'B'))),
                    tier: str = Query(None, description='Quality tier filter: A, B or `A,B`.'), limit: int = 50, offset: int = 0):
        """The tables and series with a county column that holds this county (in any spelling: `CLUJ`, `Cluj`, `12`), from `keys.duckdb`. Each item has the size of the table, its tier and the links.
        Example: `/v1/keys/county/CJ`."""
        limited(request)
        return api.keys_lookup('county', code, limit, offset, tier)

    @app.get('/v1/keys/cui/{cui}', tags=['1. Find'], summary='Tables and series that name one institution (tax ID)')
    def keys_cui(request: Request, cui: str = Path(description='A tax ID (CUI), with or without RO.', openapi_examples=ex(mf=('A ministry', '4221992'))),
                 tier: str = Query(None, description='Quality tier filter: A, B or `A,B`.'), limit: int = 50, offset: int = 0):
        """The tables and series with a tax-ID column that holds this tax ID. When the list of institutions has it: the name, the county and the `institutii-publice` id.
        Institution names: institutii-publice (org.gov2.ro)."""
        limited(request)
        return api.keys_lookup('cui', cui, limit, offset, tier)

    @app.get('/v1/columns', tags=['1. Find'], summary='Search columns across all tables')
    def columns(q: str = Query(None, description='A part of the column name or of the header text in the file.',
                               openapi_examples=ex(siruta=('SIRUTA codes', 'siruta'), cui=('CUI codes', 'cui'), county=('County', 'judet'))),
                limit: int = 100, offset: int = 0):
        return api.columns(q or None, limit, offset)

    @app.post('/v1/sql', tags=['3. Data'], summary='Read-only SQL over the table views')
    def sql(request: Request, body: SqlBody = Body(openapi_examples=EX_SQL)):
        """One `SELECT` (or `WITH`) statement over the table views. A view name is `t_<resource id>_s<sheet>_t<table>`,
        with `_` for `-`; the table description gives it. Limits: 1,000 rows and 10 seconds.
        The SQL cannot read files, attach databases or change settings.
        A table view is made on the first statement that names it, so `information_schema` does not list all views:
        use `/v1/tables` to find the view names. One statement runs at a time (a second one waits up to 5 s, then gets 429)."""
        limited(request)
        return api.run_sql(body.sql)

    for r in sub.routes:                    # the /mcp route; its lifespan is run above
        app.router.routes.append(r)
    app.add_middleware(ClientKey)
    if os.path.isdir(EXPLORER_DIR):         # last, so that it does not hide a route
        app.add_middleware(ExplorerHeaders)
        app.mount('/', StaticFiles(directory=EXPLORER_DIR, html=True), name='explorer')
    return app


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--parsed', required=True)
    ap.add_argument('--catalog', required=True)
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=8010)
    ap.add_argument('--debug', action='store_true')
    ap.add_argument('--allowed-host', action='append', default=[], metavar='NAME', help='a public host name: the MCP accepts it as Host and https://NAME as Origin (repeatable)')
    ap.add_argument('--proxy-headers', action='store_true', help='take the client address from X-Forwarded-For when the peer is 127.0.0.1 (use behind cloudflared)')
    ap.add_argument('--rate-limit', type=int, default=MCP_CALLS_PER_MINUTE, help='MCP calls, and /sql and row requests, per minute for each client (default %(default)s)')
    ap.add_argument('--global-rate-limit', type=int, default=MCP_GLOBAL_CALLS_PER_MINUTE, help='MCP calls per minute for all clients (default %(default)s)')
    ap.add_argument('--memory-limit', default='1GB', help='DuckDB memory limit of the SQL connection (default %(default)s)')
    ap.add_argument('--catalog-memory-limit', default='512MB', help='DuckDB memory limit of the catalog and search connection (default %(default)s)')
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.debug else logging.INFO, format='%(asctime)s %(message)s')
    import uvicorn
    app = create_app(a.parsed, a.catalog, allowed_hosts=a.allowed_host, debug=a.debug, rate_limit=a.rate_limit, global_rate_limit=a.global_rate_limit, memory_limit=a.memory_limit, catalog_memory_limit=a.catalog_memory_limit)
    kw = {'proxy_headers': True, 'forwarded_allow_ips': '127.0.0.1'} if a.proxy_headers else {}
    uvicorn.run(app, host=a.host, port=a.port, log_level='debug' if a.debug else 'info', **kw)


if __name__ == '__main__':
    main()
