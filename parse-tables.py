"""P10c: parse downloaded resource files into Parquet tables and one catalog DuckDB.

Usage (needs python-calamine and duckdb; the input files are untrusted, so use -I and run from outside the files folder):
  python3 -I parse-tables.py --files DIR --catalog data/data.gov.ro/datasets.jsonl --out DIR \\
      [--fields data/data.gov.ro/fields.jsonl] [--only RESOURCE_ID ...] [--debug]

--files holds one folder per resource id (the layout of the spike and of the P10b mirror).
Output: <out>/tables/<resource_id>/<sheet>-<table>.parquet, <out>/catalog.duckdb, <out>/review.csv.
Catalog tables: resources, tables, columns, datapusher; view anpm_air_quality (when ANPM files exist).
A resource is skipped when its sha256 and the parser version equal the ones in the catalog.
The script sends no network requests. It never runs code from an input file.
The header rule v2 and the ANPM adapter come from tools/parse-spike.py.
"""
import argparse, collections, csv, datetime as dt, hashlib, json, logging, math, os, re, shutil, sys, tempfile, time, unicodedata, zipfile

PARSER_VERSION = 1
MAXB = 10 * 1024 * 1024
ANPM_ORG = 'agentia-nationala-pentru-protectia-mediului'
ANPM_COLS = ['resource_id', 'station_code', 'station_description', 'parameter_name', 'formula', 'date', 'value',
             'validated', 'certified', 'version']
log = logging.getLogger('parse-tables')


# ---------------------------------------------------------------- cells and format sniffing
def empty(v):
    return v is None or (isinstance(v, str) and not v.strip())


def kind(v):
    """e empty, b bool, n number, d date, s string. A string that looks like a number is a number."""
    if empty(v):
        return 'e'
    if isinstance(v, bool):
        return 'b'
    if isinstance(v, (int, float)):
        return 'n'
    if isinstance(v, (dt.datetime, dt.date)):
        return 'd'
    if re.fullmatch(r'[-+]?\d+([.,]\d+)?%?', str(v).strip()):
        return 'n'
    return 's'


def sniff(path):
    """Real format by magic bytes: xlsx, ods, xls, doc, docx, pdf, xml, html, text, zip-other, zip-bad."""
    with open(path, 'rb') as f:
        b = f.read(8)
    if b[:4] == b'PK\x03\x04':
        try:
            names = zipfile.ZipFile(path).namelist()
        except Exception:
            return 'zip-bad'
        if 'mimetype' in names:
            return 'ods'
        if any(n.startswith('xl/') for n in names):
            return 'xlsx'
        if any(n.startswith('word/') for n in names):
            return 'docx'
        return 'zip-other'
    if b[:4] == bytes.fromhex('d0cf11e0'):
        with open(path, 'rb') as f:
            raw = f.read(MAXB)
        return 'doc' if 'WordDocument'.encode('utf-16-le') in raw or b'WordDocument' in raw else 'xls'
    if b[:4] == b'%PDF':
        return 'pdf'
    s = b.lstrip(b'\xef\xbb\xbf \r\n\t').lower()
    if s.startswith(b'<?xml'):
        return 'xml'
    if s.startswith(b'<!doc') or s.startswith(b'<html'):
        return 'html'
    return 'text'


# ---------------------------------------------------------------- table finding (header rule v2, from the spike)
YEAR = re.compile(r'(19|20)\d\d([.,]0)?')
TOTAL = re.compile(r'^\s*(total|din care|suma|rezultat|sold)\b', re.I)


def trim(row):
    row = list(row)
    while row and empty(row[-1]):
        row.pop()
    return row


def nonempty(row):
    return sum(1 for v in row if not empty(v))


def split_blocks(rows):
    """Blocks of non-blank rows; a blank row ends a block. Returns [(start, end_exclusive)]."""
    blocks, s = [], None
    for i, r in enumerate(rows):
        if nonempty(r) == 0:
            if s is not None:
                blocks.append((s, i)); s = None
        elif s is None:
            s = i
    if s is not None:
        blocks.append((s, len(rows)))
    return blocks


def find_header(rows, a, b):
    """Rule v2: in the first 30 rows of the block, the first row that has at least 40% of the modal width W filled,
    at least 80% string cells, at least 90% distinct values, and is followed within the next 3 non-blank rows
    by a row with at least 50% of W filled. Returns (row index or None, W)."""
    cnt = collections.Counter(nonempty(rows[i]) for i in range(a, b) if nonempty(rows[i]) >= 2)
    if not cnt:
        return None, 0
    W = max(cnt.items(), key=lambda kv: (kv[1], kv[0]))[0]
    for i in range(a, min(b - 1, a + 30)):
        vals = [v for v in rows[i] if not empty(v)]
        if len(vals) < 2 or len(vals) < 0.4 * W:
            continue
        if [kind(v) for v in vals].count('s') < 0.8 * len(vals):
            continue
        sv = [str(v).strip().lower() for v in vals]
        if len(set(sv)) < 0.9 * len(sv):
            continue
        nxt = [rows[j] for j in range(i + 1, b) if nonempty(rows[j])][:3]
        if not any(nonempty(r_) >= 0.5 * W for r_ in nxt):
            continue
        return i, W
    return None, W


def merge_blocks(rows, blocks):
    """A block of 1-3 header-like rows, followed within 5 blank rows by another block, joins that block."""
    out, i = [], 0
    while i < len(blocks):
        a, b = blocks[i]
        if i + 1 < len(blocks) and b - a <= 3 and blocks[i + 1][0] - b <= 5 and all(
                nonempty(rows[j]) >= 2 and [kind(v) for v in rows[j] if not empty(v)].count('s') >= 0.8 * nonempty(rows[j])
                for j in range(a, b)):
            out.append((a, blocks[i + 1][1])); i += 2
        else:
            out.append((a, b)); i += 1
    return out


def text_of(rows):
    """Text of the non-empty cells of some rows, for table notes."""
    parts = []
    for r in rows:
        t = ' '.join(str(v).strip() for v in r if not empty(v))
        if t:
            parts.append(re.sub(r'\s+', ' ', t))
    return ' | '.join(parts)


def analyse_block(rows, a, b):
    """One candidate table from rows[a:b]. Returns a dict; 'good' is true when it has a header, 2+ data rows, 2+ columns."""
    h, W = find_header(rows, a, b)
    issues = []
    if h is None:
        if b - a < 3 or W < 2:
            return dict(start=a, end=b, header_row=None, ncols=W, nrows=b - a, header=[], issues=['no_table_or_header'], good=False, notes=[text_of(rows[a:b])])
        issues.append('no_header')
        h = a - 1
        data_start = a
    else:
        data_start = h + 1
        if h > a:
            issues.append('title_rows')
        nxt = rows[h + 1] if h + 1 < b else []
        nk = [kind(v) for v in nxt if not empty(v)]
        if nk and nk.count('s') == len(nk) and h + 2 < b:
            below = [kind(v) for v in rows[h + 2] if not empty(v)]
            if below and below.count('n') >= 0.5 * len(below):
                issues.append('multi_row_header')
                data_start = h + 2
        hv = trim(rows[h])
        if nonempty(hv) < len(hv) * 0.85 and nonempty(hv) >= 2:
            issues.append('merged_header')
    end = b
    note_rows = []
    while end - 1 > data_start and W >= 3 and nonempty(rows[end - 1]) == 1:
        end -= 1; note_rows.append(rows[end])
    if note_rows:
        issues.append('notes_below')
    if end - 1 > data_start:
        first = next((v for v in rows[end - 1] if not empty(v)), None)
        if isinstance(first, str) and TOTAL.match(first):
            issues.append('totals_row')
    hdr = rows[h] if h >= a else []
    width = max([len(trim(r)) for r in rows[data_start:end]] + [len(trim(hdr))]) if end > data_start else len(trim(hdr))
    hdr_cells = [None if empty(v) else str(v).strip() for v in list(hdr) + [None] * (width - len(hdr))][:width]
    if sum(1 for v in hdr_cells if v and YEAR.fullmatch(v)) >= 3:
        issues.append('years_as_columns')
    if any(isinstance(v, float) for v in hdr):
        issues.append('float_header_names')
    if any(v is None for v in hdr_cells) and 'no_header' not in issues:
        issues.append('blank_header_cells')
    nrows = end - data_start
    good = nrows >= 2 and width >= 2 and 'no_header' not in issues
    notes = [text_of(rows[a:h])] if (good and h > a) else []
    notes += [text_of(reversed(note_rows))] if note_rows else []
    return dict(start=a, end=end, header_row=h if h >= a else None, data_start=data_start, ncols=width, nrows=nrows,
                header=hdr_cells, issues=issues, good=good, notes=[n for n in notes if n], W=W)


# ---------------------------------------------------------------- header names and column types
def clean_header_text(v):
    """Source text of one header cell. A float 2008.0 becomes '2008'."""
    if empty(v):
        return ''
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    s = re.sub(r'\s+', ' ', str(v)).strip()
    m = re.fullmatch(r'(\d+)\.0', s)
    return m.group(1) if m else s


RESERVED = set('all analyse analyze and any array as asc asymmetric both case cast check collate column constraint create '
               'default deferrable desc describe distinct do else end except false fetch for foreign from grant group having '
               'in initially intersect into lateral leading limit not null offset on only or order pivot placing primary '
               'qualify references returning select some symmetric table then to trailing true union unique unpivot using '
               'variadic when where window with'.split())


def slug(text, n):
    s = unicodedata.normalize('NFKD', text)
    s = ''.join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r'[^a-z0-9]+', '_', s).strip('_')[:60].strip('_')
    if not s:
        return 'col_%d' % n
    if s[0].isdigit():
        s = 'c_' + s
    if s in RESERVED:
        s += '_'
    return s


def unique_names(texts):
    """SQL-safe unique names. A duplicate gets the suffix _2, _3, ... ."""
    out, seen = [], set()
    for n, t in enumerate(texts, 1):
        base = slug(t, n)
        name, k = base, 2
        while name in seen:
            name = '%s_%d' % (base, k); k += 1
        seen.add(name); out.append(name)
    return out


def header_texts(rows, hfirst, hlast, width, merges):
    """One source text per column. A header on several rows joins its parts with ' / '. A merged cell fills to the right."""
    grid = []
    in_header = any(r1 <= hlast and r2 >= hfirst and c2 > c1 for (r1, c1), (r2, c2) in merges)
    for r in range(hfirst, hlast + 1):
        line = [clean_header_text(rows[r][c]) if c < len(rows[r]) else '' for c in range(width)]
        for (r1, c1), (r2, c2) in merges:
            if r1 <= r <= r2 and c2 > c1 and r1 == r:
                for c in range(c1 + 1, min(c2, width - 1) + 1):
                    if not line[c]:
                        line[c] = line[c1]
        grid.append(line)
    if not in_header and len(grid) > 1:  # no merged range in the header rows: a blank cell in an upper row continues the cell on its left
        for k in range(len(grid) - 1):
            for c in range(1, width):
                if not grid[k][c] and grid[k][c - 1] and grid[k + 1][c]:
                    grid[k][c] = grid[k][c - 1]
    out = []
    for c in range(width):
        parts = []
        for line in grid:
            if line[c] and (not parts or parts[-1] != line[c]):
                parts.append(line[c])
        out.append(' / '.join(parts))
    return out


INT_RE = re.compile(r'[-+]?(0|[1-9]\d{0,17})')
DEC_RE = re.compile(r'[-+]?\d{1,15}\.\d{1,15}')


def to_text(v):
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() and abs(v) < 1e15 else repr(v)
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat()
    return str(v)


def column_type(vals):
    """Type of a column from its non-empty values. Mixed types stay VARCHAR."""
    if not vals:
        return 'VARCHAR'
    if all(isinstance(v, bool) for v in vals):
        return 'BOOLEAN'
    if any(isinstance(v, bool) for v in vals):
        return 'VARCHAR'
    if all(isinstance(v, (int, float)) for v in vals):
        if any(isinstance(v, float) and not math.isfinite(v) for v in vals):
            return 'VARCHAR'
        if all(float(v).is_integer() and abs(v) < 9e15 for v in vals):
            return 'BIGINT'
        return 'DOUBLE'
    if all(isinstance(v, dt.datetime) for v in vals):
        return 'DATE' if all(v.time() == dt.time(0) for v in vals) else 'TIMESTAMP'
    if all(isinstance(v, dt.date) and not isinstance(v, dt.datetime) for v in vals):
        return 'DATE'
    if all(isinstance(v, str) for v in vals):
        s = [v.strip() for v in vals]
        if all(INT_RE.fullmatch(x) for x in s):
            return 'BIGINT'
        if all(INT_RE.fullmatch(x) or DEC_RE.fullmatch(x) for x in s):
            return 'DOUBLE'
    return 'VARCHAR'


# ---------------------------------------------------------------- tables from rows
def extract_tables(rows, merges=()):
    """All tables of one sheet. rows: list of lists. merges: [((r1, c1), (r2, c2))].
    Returns dicts with names, source texts, types, data (list of columns), confidence, issues, notes."""
    blocks = [analyse_block(rows, a, b) for (a, b) in merge_blocks(rows, split_blocks(rows))]
    good = [i for i, t in enumerate(blocks) if t['good']]
    if not good:  # a sheet with no table: a block with a header and one data row still counts (header rule v2 found its header)
        for i, t in enumerate(blocks):
            if t.get('header_row') is not None and t['nrows'] >= 1 and t['ncols'] >= 2 and 'no_header' not in t['issues']:
                t['good'] = True; t['issues'].append('single_row'); good.append(i)
    for i, t in enumerate(blocks):  # text of title and note blocks becomes table notes
        if good and not t['good']:
            if i < good[0]:
                blocks[good[0]]['notes'].insert(0, text_of(rows[t['start']:t['end']]))
                blocks[good[0]]['issues'].append('title_rows')
            elif i > good[-1] and t['nrows'] <= 5:
                blocks[good[-1]]['notes'].append(text_of(rows[t['start']:t['end']]))
                blocks[good[-1]]['issues'].append('notes_below')
        elif not t['good']:
            log.debug('  block rows %d-%d skipped: %s', t['start'], t['end'], ','.join(t['issues']))
    out = []
    for t in blocks:
        if not t['good']:
            continue
        hfirst = t['header_row']
        hlast = t['data_start'] - 1
        raw_w = t['ncols']
        data = [list(r) + [None] * (raw_w - len(r)) if len(r) < raw_w else list(r[:raw_w]) for r in rows[t['data_start']:t['end']]]
        texts = header_texts(rows, hfirst, hlast, raw_w, merges)
        keep = [c for c in range(raw_w) if texts[c] or any(not empty(r[c]) for r in data)]
        if len(keep) < raw_w:
            t['issues'].append('empty_columns')
        texts = [texts[c] for c in keep]
        cols = [[r[c] for r in data] for c in keep]
        issues = sorted(set(t['issues']))
        notes = [n for n in t['notes'] if n]
        reasons = []
        conf = 1.0

        def pen(name, amount):
            nonlocal conf
            reasons.append(name); conf -= amount
        if 'multi_row_header' in issues:
            pen('multi_row_header', 0.10)
        if 'blank_header_cells' in issues:
            pen('blank_header_cells', 0.15)
        if 'merged_header' in issues:
            pen('merged_header', 0.10)
        nvals = len(data) * len(cols)
        empties = sum(1 for col in cols for v in col if empty(v))
        if nvals and empties / nvals > 0.5:
            pen('sparse', 0.15)
        if len(data) < 5:
            pen('short_table', 0.15)
        if len(data) < 2:
            pen('single_row', 0.2)
        if len(cols) < 2:
            pen('one_column', 0.5)
        if texts and (sum(len(x) for x in texts) / len(texts) > 50 or max(len(x) for x in texts) > 120):
            pen('long_header_text', 0.2)
        kinds = [kind(v) for col in cols for v in col[:50] if not empty(v)]
        if len(cols) == 2 and kinds and kinds.count('s') >= 0.9 * len(kinds):
            avg = [sum(len(str(v)) for v in c[:50] if not empty(v)) / max(1, sum(1 for v in c[:50] if not empty(v))) for c in cols]
            if max(avg) >= 20:
                issues.append('two_column_dictionary'); pen('two_column_dictionary', 0.4)
        elif kinds and kinds.count('s') == len(kinds) and len(data) >= 3 and len(cols) >= 3:
            pen('all_text', 0.1)
        first_col = [v for v in cols[0] if not empty(v)] if cols else []
        if len(cols) >= 6 and len(data) <= len(cols) / 2 and first_col and all(isinstance(v, str) for v in first_col) \
                and len(set(first_col)) == len(first_col):
            issues.append('transposed'); pen('transposed', 0.3)
        nonempty_hdr = sum(1 for x in texts if x)
        if texts and nonempty_hdr < 0.6 * len(texts):
            pen('sparse_header', 0.2)
        if t['header_row'] - t['start'] > 5:
            pen('header_far_from_top', 0.1)
        out.append(dict(
            header_first=hfirst, header_last=hlast, first_data_row=t['data_start'], nrows=len(data), ncols=len(cols),
            sources=texts, names=unique_names(texts), cols=cols, issues=sorted(set(issues)), reasons=reasons,
            confidence=round(max(0.0, min(1.0, conf)), 2), notes=re.sub(r'\s+', ' ', ' | '.join(notes))[:2000]))
    return out


# ---------------------------------------------------------------- readers
def read_xl(path):
    """[(sheet name, rows, merged ranges)] for XLSX, XLS and ODS."""
    from python_calamine import CalamineWorkbook
    with open(path, 'rb') as fh:  # by content, not by extension: an XLSX file can be named .xls
        wb = CalamineWorkbook.from_filelike(fh)
    out = []
    for si, name in enumerate(wb.sheet_names):
        sh = wb.get_sheet_by_index(si)
        rows = sh.to_python(skip_empty_area=False)
        try:
            merges = [tuple(map(tuple, m)) for m in (sh.merged_cell_ranges or [])]
        except Exception:
            merges = []
        out.append((name, rows, merges))
    return out


def decode_text(raw):
    """UTF-8 (with or without BOM), UTF-16 with BOM, else cp1250."""
    if raw[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return raw.decode('utf-16'), 'utf-16'
    try:
        return raw.decode('utf-8-sig'), 'utf-8'
    except UnicodeDecodeError:
        return raw.decode('cp1250', errors='replace'), 'cp1250'


def read_csv_rows(path, tmpdir):
    """Rows of a CSV file as strings. The sniffed delimiter is tried first; if the result has one column, a fallback list is tried."""
    import duckdb
    txt, enc = decode_text(open(path, 'rb').read())
    tmp = os.path.join(tmpdir, 'csv-decoded.csv')
    with open(tmp, 'w', encoding='utf-8', newline='') as fh:
        fh.write(txt)
    con = duckdb.connect()
    try:
        def read(delim):
            kw = dict(header=False, all_varchar=True, null_padding=True, ignore_errors=True, parallel=False)
            if delim:
                kw['delimiter'] = delim
            return [list(r) for r in con.read_csv(tmp, **kw).fetchall()]

        def score(rows):
            """Modal width times the share of rows with that width: higher means a more consistent table."""
            c = collections.Counter(len(trim(r)) for r in rows if nonempty(r))
            if not c:
                return 0, 0
            w, k = max(c.items(), key=lambda kv: (kv[1], kv[0]))
            return w * k / sum(c.values()), w
        try:
            delim = con.execute('select Delimiter from sniff_csv(?)', [tmp]).fetchall()[0][0]
        except Exception as e:
            log.debug('  sniff_csv failed: %s', str(e)[:100]); delim = None
        rows = read(delim)
        best, w = score(rows)
        log.debug('  sniffed delimiter %r: modal width %d, score %.2f', delim, w, best)
        # A comma inside a cell can fool the sniffer: try the fallback list and keep the most consistent result (width 2 or more).
        for d in [',', ';', '|', '^', '\t']:
            if d == delim:
                continue
            try:
                r2 = read(d)
            except Exception as e:
                log.debug('  fallback delimiter %r failed: %s', d, str(e)[:80]); continue
            s2, w2 = score(r2)
            log.debug('  fallback delimiter %r: modal width %d, score %.2f', d, w2, s2)
            if s2 > best and w2 >= 2:
                rows, best, delim = r2, s2, d
        log.debug('  csv encoding=%s delimiter=%r rows=%d', enc, delim, len(rows))
        return rows, dict(encoding=enc, delimiter=delim)
    finally:
        con.close()


def parse_anpm(path, rid):
    """ANPM air-quality XML to a long table. Returns (rows, readings, other_root). A file without readings gives no rows."""
    import xml.etree.ElementTree as ET
    root = ET.parse(path).getroot()
    ln = lambda t: t.rsplit('}', 1)[-1]
    stations = [st for st in root if ln(st.tag) == 'station']
    if not stations and 'air-quality' not in root.tag:
        return [], 0, ln(root.tag)
    rows = []
    for st in stations:
        for p in st:
            if ln(p.tag) != 'parameter':
                continue
            for m in p:
                rows.append([rid, st.get('code'), st.get('description'), p.get('name'), p.get('formula'), m.get('date'),
                             m.get('value'), m.get('validated'), m.get('certified'), m.get('version')])
    return rows, len(rows), None


# ---------------------------------------------------------------- writing
def write_parquet(con, tmpdir, path, names, cols, types):
    """Writes columns (lists of cell values) to Parquet. DuckDB reads them from a temporary CSV with explicit types."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = os.path.join(tmpdir, 'table.csv')
    with open(tmp, 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh)
        for row in zip(*cols):
            w.writerow(['' if empty(v) else to_text(v) for v in row])
    spec = ', '.join("'%s': '%s'" % (n, t) for n, t in zip(names, types))
    con.execute("COPY (SELECT * FROM read_csv(?, header=false, auto_detect=false, delim=',', columns={%s}, nullstr='', new_line='\\r\\n', parallel=false, quote='\"', escape='\"')) "
                "TO ? (FORMAT PARQUET, COMPRESSION ZSTD)" % spec, [tmp, path])


# ---------------------------------------------------------------- catalog
SCHEMA = """
create table if not exists resources(resource_id varchar primary key, package_id varchar, organization varchar,
  declared_format varchar, real_format varchar, bytes bigint, sha256 varchar, status varchar, error varchar,
  parser_version integer, parsed_at varchar);
create table if not exists tables(table_id varchar primary key, resource_id varchar, sheet_index integer, sheet_name varchar,
  table_index integer, header_first integer, header_last integer, data_rows bigint, columns integer, confidence double,
  issues varchar[], reasons varchar[], notes varchar, parquet_path varchar);
create table if not exists columns(table_id varchar, position integer, source_text varchar, name varchar, type varchar,
  empty_share double);
create table if not exists datapusher(resource_id varchar, table_id varchar, datapusher_fields varchar[], our_header varchar[],
  equal boolean, jaccard double);
"""


def norm_name(v):
    v = re.sub(r'\s+', ' ', str(v or '')).strip().lower()
    return re.sub(r'\.0$', '', v)


def load_catalog(path):
    meta = {}
    with open(path) as fh:
        for line in fh:
            p = json.loads(line)
            org = (p.get('organization') or {}).get('name', '')
            for r in p.get('resources', []):
                meta[r['id']] = dict(package_id=p['id'], org=org, fmt=(r.get('format') or '').upper().lstrip('.'))
    return meta


def load_fields(path):
    out = {}
    if path and os.path.exists(path):
        for line in open(path):
            r = json.loads(line)
            if r.get('status') == 'ok':
                out[r['resource_id']] = [norm_name(f['id']) for f in r['fields'] if f['id'] != '_id']
    return out


def find_file(d):
    p = os.path.join(d, 'file')
    if os.path.isfile(p) and not os.path.islink(p):
        return p
    for n in sorted(os.listdir(d)):
        p = os.path.join(d, n)
        if os.path.isfile(p) and not os.path.islink(p):
            return p
    return None


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def process_resource(con, out, tmpdir, rid, path, meta, fields):
    """Parses one file. Returns (resource record, table records). Writes the Parquet files. Never raises."""
    rec = dict(resource_id=rid, package_id=meta.get('package_id'), organization=meta.get('org'), declared_format=meta.get('fmt'),
               real_format=None, bytes=None, sha256=None, status='error', error=None)
    tabs = []
    try:
        rec['bytes'] = os.path.getsize(path)
        rec['sha256'] = sha256_of(path)
        if rec['bytes'] > MAXB:
            rec['status'] = 'skipped_large'
            log.debug('%s: %d bytes, skipped_large', rid, rec['bytes'])
            return rec, tabs, []
        real = sniff(path)
        rec['real_format'] = real
        log.debug('%s: declared=%s real=%s bytes=%d', rid, rec['declared_format'], real, rec['bytes'])
        sheets, anpm = [], None
        if real in ('xlsx', 'xls', 'ods'):
            sheets = read_xl(path)
        elif real == 'text':
            rows, info = read_csv_rows(path, tmpdir)
            sheets = [('csv', rows, [])]
        elif real == 'xml':
            rows, n, other = parse_anpm(path, rid)
            if other:
                rec['status'], rec['error'] = 'no_table', 'xml_unsupported:' + other
            elif not n:
                rec['status'], rec['error'] = 'no_table', 'no_readings'
            else:
                anpm = rows
        else:
            rec['status'], rec['error'] = 'no_table', 'not_a_table:' + real
        if anpm:
            tp = 'tables/%s/anpm-0.parquet' % rid
            cols = [list(c) for c in zip(*anpm)]
            names = ANPM_COLS
            write_parquet(con, tmpdir, os.path.join(out, tp), names, cols, ['VARCHAR'] * len(names))
            tabs.append(dict(table_id='%s/anpm/0' % rid, sheet_index=0, sheet_name='anpm', table_index=0, header_first=None,
                             header_last=None, data_rows=len(anpm), columns=len(names), confidence=1.0, issues=[], reasons=[],
                             notes='', parquet_path=tp, cols=[dict(position=i + 1, source_text=n, name=n, type='VARCHAR',
                                                                  empty_share=sum(1 for v in c if empty(v)) / len(c))
                                                              for i, (n, c) in enumerate(zip(names, cols))]))
            rec['status'] = 'ok'
        for si, (sname, rows, merges) in enumerate(sheets):
            log.debug('  sheet %d %r: %d rows, %d merged ranges', si, sname, len(rows), len(merges))
            for ti, t in enumerate(extract_tables(rows, merges)):
                types = [column_type([v for v in c if not empty(v)]) for c in t['cols']]
                tp = 'tables/%s/%d-%d.parquet' % (rid, si, ti)
                write_parquet(con, tmpdir, os.path.join(out, tp), t['names'], t['cols'], types)
                log.debug('  table %d-%d: header rows %d-%d, %d rows x %d cols, confidence %.2f, issues=%s reasons=%s',
                          si, ti, t['header_first'], t['header_last'], t['nrows'], t['ncols'], t['confidence'], t['issues'], t['reasons'])
                tabs.append(dict(table_id='%s/%d/%d' % (rid, si, ti), sheet_index=si, sheet_name=sname, table_index=ti,
                                 header_first=t['header_first'], header_last=t['header_last'], data_rows=t['nrows'],
                                 columns=t['ncols'], confidence=t['confidence'], issues=t['issues'], reasons=t['reasons'],
                                 notes=t['notes'], parquet_path=tp,
                                 cols=[dict(position=i + 1, source_text=t['sources'][i], name=t['names'][i], type=types[i],
                                            empty_share=round(sum(1 for v in c if empty(v)) / max(1, len(c)), 4))
                                       for i, c in enumerate(t['cols'])]))
        if sheets:
            rec['status'] = 'ok' if tabs else 'no_table'
            if not tabs:
                rec['error'] = 'no_table'
    except Exception as e:
        rec['status'], rec['error'] = 'error', repr(e)[:300]
        shutil.rmtree(os.path.join(out, 'tables', rid), ignore_errors=True)
        tabs = []
        log.debug('%s: error %s', rid, rec['error'])
    dp = []
    first = next((t for t in tabs if t['sheet_index'] == 0), None)
    if rid in fields and rec['status'] != 'skipped_large':
        ours = [norm_name(c['source_text']) for c in first['cols']] if first else []
        a, b = set(ours), set(fields[rid])
        dp.append(dict(resource_id=rid, table_id=first['table_id'] if first else None, datapusher_fields=fields[rid],
                       our_header=ours, equal=(ours == fields[rid]) if first else None,
                       jaccard=round(len(a & b) / max(1, len(a | b)), 3) if first else None))
    return rec, tabs, dp


def store(con, rec, tabs, dp):
    rid = rec['resource_id']
    con.execute('begin')
    con.execute("delete from columns where table_id in (select table_id from tables where resource_id=?)", [rid])
    for t in ('tables', 'datapusher', 'resources'):
        con.execute('delete from %s where resource_id=?' % t, [rid])
    con.execute('insert into resources values (?,?,?,?,?,?,?,?,?,?,?)',
                [rec['resource_id'], rec['package_id'], rec['organization'], rec['declared_format'], rec['real_format'],
                 rec['bytes'], rec['sha256'], rec['status'], rec['error'], PARSER_VERSION,
                 dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')])
    for t in tabs:
        con.execute('insert into tables values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    [t['table_id'], rid, t['sheet_index'], t['sheet_name'], t['table_index'], t['header_first'], t['header_last'],
                     t['data_rows'], t['columns'], t['confidence'], t['issues'], t['reasons'], t['notes'], t['parquet_path']])
        con.executemany('insert into columns values (?,?,?,?,?,?)',
                        [[t['table_id'], c['position'], c['source_text'], c['name'], c['type'], c['empty_share']] for c in t['cols']])
    for d in dp:
        con.execute('insert into datapusher values (?,?,?,?,?,?)',
                    [d['resource_id'], d['table_id'], d['datapusher_fields'], d['our_header'], d['equal'], d['jaccard']])
    con.execute('commit')


def finish(con, out):
    """review.csv and the ANPM view."""
    rows = con.execute("select t.table_id, t.confidence, array_to_string(t.reasons, ';'), array_to_string(t.issues, ';'), "
                       "t.header_first, t.data_rows, t.columns, r.organization from tables t join resources r using(resource_id) "
                       "where t.confidence < 0.7 order by t.confidence, t.table_id").fetchall()
    with open(os.path.join(out, 'review.csv'), 'w', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['table_id', 'confidence', 'reasons', 'issues', 'header_first', 'data_rows', 'columns', 'organization'])
        w.writerows(rows)
    n = con.execute("select count(*) from tables where sheet_name='anpm'").fetchone()[0]
    con.execute('drop view if exists anpm_air_quality')
    if n:
        glob = os.path.join(os.path.abspath(out), 'tables', '*', 'anpm-0.parquet').replace("'", "''")
        con.execute("create view anpm_air_quality as select resource_id, station_code, station_description, parameter_name, formula, "
                    "try_cast(\"date\" as timestamp) as date, try_cast(\"value\" as double) as value, validated, certified, version "
                    "from read_parquet('%s', union_by_name=true)" % glob)
    return len(rows)


def run(files, catalog, out, fields_path=None, only=None):
    import duckdb
    os.makedirs(out, exist_ok=True)
    meta = load_catalog(catalog)
    fields = load_fields(fields_path)
    con = duckdb.connect(os.path.join(out, 'catalog.duckdb'))
    con.execute(SCHEMA)
    done = {r[0]: (r[1], r[2]) for r in con.execute('select resource_id, sha256, parser_version from resources').fetchall()}
    ids = sorted(d for d in os.listdir(files) if os.path.isdir(os.path.join(files, d)))
    if only:
        ids = [i for i in ids if i in set(only)]
    stats = collections.Counter()
    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix='parse-tables-') as tmpdir:
        for rid in ids:
            path = find_file(os.path.join(files, rid))
            if not path:
                log.debug('%s: no file', rid); stats['no_file'] += 1
                continue
            sha = sha256_of(path)
            if done.get(rid) == (sha, PARSER_VERSION):
                log.debug('%s: sha256 unchanged, skipped', rid); stats['unchanged'] += 1
                continue
            shutil.rmtree(os.path.join(out, 'tables', rid), ignore_errors=True)
            rec, tabs, dp = process_resource(con, out, tmpdir, rid, path, meta.get(rid, {}), fields)
            store(con, rec, tabs, dp)
            stats[rec['status']] += 1
    n_review = finish(con, out)
    con.close()
    stats['review_rows'] = n_review
    stats['secs'] = round(time.time() - t0, 1)
    return dict(stats)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--files', required=True)
    ap.add_argument('--catalog', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--fields')
    ap.add_argument('--only', nargs='*')
    ap.add_argument('--debug', action='store_true', help='log each decision (format, blocks, header rows, confidence)')
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.debug else logging.WARNING, format='%(message)s', stream=sys.stderr)
    print(json.dumps(run(a.files, a.catalog, a.out, a.fields, a.only)))


if __name__ == '__main__':
    main()
