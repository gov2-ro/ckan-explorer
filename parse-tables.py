"""P10c: parse downloaded resource files into Parquet tables and one catalog DuckDB.

Usage (needs python-calamine and duckdb; the input files are untrusted, so use -I and run from outside the files folder):
  python3 -I parse-tables.py --files DIR --catalog data/data.gov.ro/datasets.jsonl --out DIR \\
      [--fields data/data.gov.ro/fields.jsonl] [--only RESOURCE_ID ...] [--debug]

--files holds one folder per resource id (the layout of the spike and of the P10b mirror).
Output: <out>/tables/<resource_id>/<sheet>-<table>.parquet, <out>/catalog.duckdb, <out>/review.csv.
Catalog tables: resources, tables, columns, datapusher; view anpm_air_quality (when ANPM files exist; it holds the absolute path of --out;
api.py does not use it: it makes its own view of each table from tables.parquet_path).
A resource is skipped when its sha256 and the parser version equal the ones in the catalog.
The script sends no network requests. It never runs code from an input file.
The header rule v2 and the ANPM adapter come from tools/parse-spike.py.
v3: each table has a boolean column `_total` (totals rows are marked, not removed); a vertical merged range below the header fills down;
a code row is never the header when a header-like row is above it; columns with a blank header and one value or none go to the table notes (wide tables).
v4: a file that writes dot decimals in text cells (8.88, not exactly 3 digits) reads `20,406` as 20406 (comma thousands); the long-header penalty
looks at the last header row only when the header has several rows (and allows 160 characters there).
v5: a row whose first text cell starts with the word `total` is a totals row; a text column of numbers reads dashes, `n/a` and notation keys as empty,
a space as the thousands separator and a unit (lei, ron, eur) after the number; a category column of the first two columns that has
blank cells under each value is filled down (issue `implicit_fill_down`); text cells lose the spaces at their start and end; a CSV file keeps the rows that DuckDB cannot parse and Python csv can (issue `csv_rows_recovered`).
"""
import argparse, collections, csv, datetime as dt, hashlib, json, logging, math, os, re, shutil, sys, tempfile, time, unicodedata, zipfile

PARSER_VERSION = 5
MAXB = 10 * 1024 * 1024
ANPM_ORG = 'agentia-nationala-pentru-protectia-mediului'
ANPM_COLS = ['resource_id', 'station_code', 'station_description', 'parameter_name', 'formula', 'date', 'value',
             'validated', 'certified', 'version']
log = logging.getLogger('parse-tables')
STATS = collections.Counter()   # v5: counts for the run summary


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
TOTAL_WORDS = {'total', 'total general', 'totaluri'}
TOTAL_START = re.compile(r'total\b')   # v5: `total judet`, `total cheltuieli`; not `totalizator`
FILL_MAX_DISTINCT = 50   # v5: a category column of the first two columns has this many values or fewer
SPARSE_MIN_COLS = 50   # v3: a table this wide, with a header, loses its columns that have a blank header and one value or none


def plain(v):
    """Lower case, no diacritics, no trailing punctuation: `TOTAL:` and `Total` give `total`."""
    s = ''.join(c for c in unicodedata.normalize('NFKD', str(v)) if not unicodedata.combining(c))
    return re.sub(r'\s+', ' ', s).strip().lower().rstrip(' :.-')


def is_total_row(r):
    """The first non-empty text cell of the row is a total word."""
    v = next((v for v in r if not empty(v) and kind(v) == 's'), None)
    return v is not None and (plain(v) in TOTAL_WORDS or TOTAL_START.match(plain(v)) is not None)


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


def hkind(v):
    """Like kind(), but a year (2019, 2020.0, '2021') counts as text: a header row of years is still a header."""
    k = kind(v)
    if k == 'n':
        t = str(int(v)) if isinstance(v, float) and v.is_integer() else str(v).strip()
        if YEAR.fullmatch(t):
            return 's'
    return k


CODE_CELL = re.compile(r'(?:[a-z]|(?:c|co|col|column|coloana|field|f)\d{0,3}|(?:c|col)?\d{0,3}\s*=\s*\S.*|\d{1,3})', re.I)


def is_code_row(r, W):
    """A row of column codes under the header: `c0 c1`, `c4=c2+c3`, `A B C`, `1 2 3`. Numbers must rise."""
    cells = [clean_header_text(v) for v in r if not empty(v)]
    if len(cells) < max(2, 0.5 * W):
        return False
    ints = []
    for c in cells:
        if not CODE_CELL.fullmatch(c):
            return False
        if re.fullmatch(r'\d{1,3}', c):
            ints.append(int(c))
    return all(x < y for x, y in zip(ints, ints[1:]))


def is_code_header(r, W):
    """A header candidate that is a code row: `C0 C1 C4=C2+C3`, or bare column letters in order (`A B C`)."""
    if not is_code_row(r, W):
        return False
    cells = [clean_header_text(v) for v in r if not empty(v)]
    if all(re.fullmatch(r'[A-Za-z]', c) for c in cells):
        return len(cells) >= 2 and all(x.lower() < y.lower() for x, y in zip(cells, cells[1:]))
    return any(re.search(r'\d', c) for c in cells)


def text_only(r):
    """A row with 1 or more non-empty cells, all text (a year counts as text)."""
    vals = [v for v in r if not empty(v)]
    return bool(vals) and all(hkind(v) == 's' for v in vals)


def is_section_row(r, W):
    """One text cell in a table of 3 or more columns: a section label, not data."""
    if W < 3 or nonempty(r) != 1:
        return False
    return kind(next(v for v in r if not empty(v))) == 's'


def is_sub_header(hdr, sub, below, W):
    """A short row of text under a header (`EURO | LEI` under `SUMA`): 20% to 50% of W cells, each cell of 20 characters
    or fewer, each cell under a header cell or right of one (a merged header), and a fuller row follows."""
    cells = [(c, v) for c, v in enumerate(sub) if not empty(v)]
    if len(cells) < 0.2 * W or len(cells) > 0.5 * W or nonempty(below) < 0.5 * W:
        return False
    for c, v in cells:
        if len(str(v).strip()) > 20:
            return False
        if not ((c < len(hdr) and not empty(hdr[c])) or (c > 0 and c - 1 < len(hdr) and not empty(hdr[c - 1]))):
            return False
    return True


def hdr_like(r, W=0):
    vals = [v for v in r if not empty(v)]
    return len(vals) >= 2 and [hkind(v) for v in vals].count('s') >= 0.8 * len(vals) and not is_code_row(r, W)


def find_header(rows, a, b):
    """Rule v2 (+ years as text, + no title row): in the first 30 rows of the block, the first row that has at least 40%
    of the modal width W filled (and more than 2 cells when W is 4 or more), at least 80% string cells, at least 90%
    distinct values, and is followed within the next 3 non-blank rows by a row with at least 50% of W filled.
    Returns (row index or None, W)."""
    cnt = collections.Counter(nonempty(rows[i]) for i in range(a, b) if nonempty(rows[i]) >= 2)
    if not cnt:
        return None, 0
    W = max(cnt.items(), key=lambda kv: (kv[1], kv[0]))[0]
    for i in range(a, min(b - 1, a + 30)):
        vals = [v for v in rows[i] if not empty(v)]
        if len(vals) < 2 or len(vals) < 0.4 * W:
            continue
        if len(vals) <= 2 and W >= 4:  # a title row such as `anexa 3 | mii lei`
            continue
        if [hkind(v) for v in vals].count('s') < 0.8 * len(vals):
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
    """Rule A: a block of 1-3 header-like rows, followed within 5 blank rows by another block, joins that block.
    Rule B (v2): a block without a header whose last row is header-like, followed within 5 blank rows by a block
    that starts with a data row (not header-like, not a code row), joins that block. This is the blank row
    between the header and the data. Rule C (v3): a block of 4 rows or fewer, all text, followed within 5 blank rows by a block that
    starts with a code row, joins that block: the text is the header of the codes."""
    out, i = [], 0
    while i < len(blocks):
        a, b = blocks[i]
        nxt_ok = i + 1 < len(blocks) and blocks[i + 1][0] - b <= 5
        if nxt_ok and b - a <= 3 and all(nonempty(rows[j]) >= 2 and [hkind(v) for v in rows[j] if not empty(v)].count('s') >= 0.8 * nonempty(rows[j])
                                         for j in range(a, b)):
            out.append((a, blocks[i + 1][1])); i += 2
        elif nxt_ok and find_header(rows, a, b)[0] is None and hdr_like(rows[b - 1]) \
                and not hdr_like(rows[blocks[i + 1][0]]) and nonempty(rows[blocks[i + 1][0]]) >= 2:
            out.append((a, blocks[i + 1][1])); i += 2
        elif nxt_ok and is_code_header(rows[blocks[i + 1][0]], 0) and b - a <= 4 and all(text_only(rows[j]) for j in range(a, b) if nonempty(rows[j])) \
                and sum(1 for j in range(a, b) for v in rows[j] if not empty(v)) >= 2:
            out.append((a, blocks[i + 1][1])); i += 2   # rule C (v3): header rows, a blank row, then a code row and the data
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
    """One candidate table from rows[a:b]. Returns a dict; 'good' is true when it has 2+ data rows and 2+ columns.
    header_row/header_last are the first and last header row (None: no header). code_row is a row of column codes
    under the header; it is not data. Data rows are the non-blank rows after the header, minus section rows."""
    h, W = find_header(rows, a, b)
    issues = []
    code_row = None
    if h is None:
        if b - a < 3 or W < 2:
            return dict(start=a, end=b, header_row=None, header_last=None, ncols=W, nrows=b - a, header=[], issues=['no_table_or_header'],
                        good=False, notes=[text_of(rows[a:b])], data_idx=[], sections=[], code_row=None)
        issues.append('no_header')
        hl, data_start = None, a
    else:
        if h > a:
            issues.append('title_rows')
        nb = lambda j: next((k for k in range(j, b) if nonempty(rows[k])), b)
        j = nb(h + 1)
        if j < b and is_code_row(rows[j], W):
            code_row = rows[j]; j = nb(j + 1)
        hl = h
        done = False
        if is_code_header(rows[h], W):  # v3: the header candidate is a code row; the header is the text above it, in this block
            up = []
            for k in range(h - 1, a - 1, -1):
                if nonempty(rows[k]) == 0:
                    continue
                if not text_only(rows[k]) or len(up) >= 3:
                    break
                up.insert(0, k)
            if len(up) > 1 and nonempty(rows[up[0]]) == 1 and next(c for c, v in enumerate(rows[up[0]]) if not empty(v)) == 0:
                up.pop(0)   # a title row in the first column
            if up and len({c for k in up for c, v in enumerate(rows[k]) if not empty(v)}) >= 2:
                code_row = rows[h]; j = nb(h + 1); h = up[0]; hl = up[-1]; done = True
                if h == a and 'title_rows' in issues:
                    issues.remove('title_rows')
                if hl > h:
                    issues.append('multi_row_header')
            else:
                issues.append('code_row_header')
        elif code_row is None and j < b and not is_code_row(rows[j], W):  # v3: text rows, then a code row: the text rows are header rows
            run, k = [], j
            while k < b and len(run) < 3 and text_only(rows[k]) and not is_code_row(rows[k], W):
                run.append(k); k = nb(k + 1)
            if run and k < b and is_code_header(rows[k], W):
                code_row = rows[k]; hl = run[-1]; j = nb(k + 1); done = True
                issues.append('multi_row_header')
        if not done and j + 1 < b and nonempty(rows[j]) >= 2:
            nk = [kind(v) for v in rows[j] if not empty(v)]
            j2 = nb(j + 1)
            if j2 < b and is_code_row(rows[j2], W):  # a code row under the sub-header: look at the row after it
                j2 = nb(j2 + 1)
            if nk.count('s') == len(nk) and j2 < b:
                below = [kind(v) for v in rows[j2] if not empty(v)]
                if below and (below.count('n') >= 0.5 * len(below) or is_sub_header(rows[h], rows[j], rows[j2], W)):
                    issues.append('multi_row_header')
                    hl = j; j = nb(j + 1)
        if code_row is None and j < b and is_code_row(rows[j], W):
            code_row = rows[j]; j = nb(j + 1)
        data_start = j
        hv = trim(rows[h])
        if nonempty(hv) < len(hv) * 0.85 and nonempty(hv) >= 2:
            issues.append('merged_header')
    if code_row is not None:
        issues.append('code_row')
    end = b
    note_rows = []
    while end - 1 > data_start and W >= 3 and nonempty(rows[end - 1]) == 1:
        end -= 1; note_rows.append(rows[end])
    if note_rows:
        issues.append('notes_below')
    data_idx, sections, cur, total_last = [], [], None, False
    for i in range(data_start, end):
        if nonempty(rows[i]) == 0:
            continue
        if is_section_row(rows[i], W):
            cur = re.sub(r'\s+', ' ', str(next(v for v in rows[i] if not empty(v)))).strip()
            if 'section_rows' not in issues:
                issues.append('section_rows')
            continue
        data_idx.append(i); sections.append(cur)
    if data_idx:
        first = next((v for v in rows[data_idx[-1]] if not empty(v)), None)
        if isinstance(first, str) and TOTAL.match(first) and len(data_idx) > 1:
            issues.append('totals_row')
            total_last = True
    hdr = rows[h] if h is not None else []
    width = max([len(trim(rows[i])) for i in data_idx] + [len(trim(hdr))])
    hdr_cells = [None if empty(v) else str(v).strip() for v in list(hdr) + [None] * (width - len(hdr))][:width]
    if sum(1 for v in hdr_cells if v and YEAR.fullmatch(v)) >= 3:
        issues.append('years_as_columns')
    if any(isinstance(v, float) for v in hdr):
        issues.append('float_header_names')
    if any(v is None for v in hdr_cells) and 'no_header' not in issues:
        issues.append('blank_header_cells')
    nrows = len(data_idx)
    good = nrows >= 2 and width >= 2 and ('no_header' not in issues or (nrows >= 5 and W >= 2))
    notes = [text_of(rows[a:h])] if (good and h is not None and h > a) else []
    notes += [text_of(reversed(note_rows))] if note_rows else []
    return dict(start=a, end=end, header_row=h, header_last=hl, data_start=data_start, ncols=width, nrows=nrows,
                header=hdr_cells, issues=issues, good=good, notes=[n for n in notes if n], W=W,
                data_idx=data_idx, sections=sections, code_row=code_row, total_last=total_last)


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


def header_texts(rows, hfirst, hlast, width, merges, has_data=None):
    """One source text per column. A header on several rows joins its parts with ' / '. A merged cell fills to the right.
    A blank cell gets a fill from the left only when its column has data (has_data[c]); an empty column stays blank."""
    grid = []
    fill = lambda c: has_data is None or has_data[c]
    in_header = any(r1 <= hlast and r2 >= hfirst and c2 > c1 for (r1, c1), (r2, c2) in merges)
    for r in range(hfirst, hlast + 1):
        line = [clean_header_text(rows[r][c]) if c < len(rows[r]) else '' for c in range(width)]
        for (r1, c1), (r2, c2) in merges:
            if r1 <= r <= r2 and c2 > c1 and r1 == r:
                for c in range(c1 + 1, min(c2, width - 1) + 1):
                    if not line[c] and fill(c):
                        line[c] = line[c1]
        grid.append(line)
    if not in_header and len(grid) > 1:  # no merged range in the header rows: a blank cell in an upper row continues the cell on its left
        for k in range(len(grid) - 1):
            for c in range(1, width):
                if not grid[k][c] and grid[k][c - 1] and grid[k + 1][c] and fill(c):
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


RO_NUM = re.compile(r'([-+]?)([1-9]\d{0,2}(?:\.\d{3})+|0|[1-9]\d*)(?:,(\d+))?(%?)')   # 1.234,56  12,5  12,5%  1.234.567  375.586
RO_MARK = re.compile(r'[-+]?(?:\d{1,15},\d{1,15}%?|[1-9]\d{0,2}(?:\.\d{3}){2,}(?:,\d+)?%?|\d+%)')  # only a Romanian number looks like this
NULLISH = {'-', '--', '\u2013', '\u2014', 'n/a', 'na', 'x', '..', '...'}
FILLER = NULLISH | {'ie', 'ne', 'nd', '\u2212', '\u2012', '---'}   # v5: an empty cell in a column of numbers (IE, NE: notation keys of emission inventories)
DASHES = {'-', '--', '---', '\u2013', '\u2014', '\u2212', '\u2012'}
SPACE_THOUSANDS = re.compile(r'[-+]?\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:\.\d+)?')
UNIT_TAIL = re.compile(r'\s*(?:lei|ron|eur|euro|usd|mii lei)\.?$', re.I)
RO_SHARE = 0.95


def ro_numbers(vals, force=False):
    """Romanian number format (1.234,56; 12,5; 12,5%). vals: the non-empty cells. Returns (type, format, parsed) or None.
    The column must hold a marker cell (a comma decimal, a percent, or two dot groups), and 95% or more of the cells
    (without '-' and 'n/a') must parse. A cell that does not parse becomes NULL. In such a column '375.586' is 375586."""
    texts = [v.strip() if isinstance(v, str) else v for v in vals]
    if not force and not any(isinstance(t, str) and RO_MARK.fullmatch(t) for t in texts):
        return None
    parsed, den, bad = [], 0, 0
    pct = comma = False
    fracs = set()
    for t in texts:
        if isinstance(t, bool):
            return None
        if isinstance(t, (int, float)):
            parsed.append(float(t)); den += 1; continue
        if not isinstance(t, str):
            return None
        if t.lower() in NULLISH:
            parsed.append(None); continue
        den += 1
        m = RO_NUM.fullmatch(t)
        if not m:
            parsed.append(None); bad += 1; continue
        sign, ip, fp, pc = m.groups()
        pct = pct or bool(pc); comma = comma or fp is not None
        if fp is not None:
            fracs.add(len(fp))
        parsed.append(float('%s%s%s' % (sign, ip.replace('.', ''), '.' + fp if fp else '')))
    if den == 0 or bad > (1 - RO_SHARE) * den or (fracs == {3} and not pct and not force):  # '1,234' alone may be English thousands
        return None
    fmt = 'ro_percent' if pct else 'ro_decimal' if comma else 'ro_thousands'
    ints = all(x is None or (float(x).is_integer() and abs(x) < 9e15) for x in parsed)
    return ('BIGINT' if ints and not pct else 'DOUBLE'), fmt, parsed


COMMA_DEC = re.compile(r'[-+]?\d+,(\d{1,2}|\d{4,})%?')
DOT3_ONE = re.compile(r'[-+]?\d{1,3}\.\d{3}')


def sheet_ro(rows):
    """True when a text cell of the sheet (or CSV file) has a comma decimal (4,03). Then '.' is a thousands separator
    in this sheet. A fraction of exactly 3 digits ('1,234') does not count: it can be English thousands."""
    return any(isinstance(v, str) and COMMA_DEC.fullmatch(v.strip()) for r in rows for v in r)


EN_DOT_DEC = re.compile(r'[-+]?\d+\.(\d{1,2}|\d{4,})')
EN_NUM = re.compile(r'[-+]?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?')


def file_en(sheets_rows):
    """v4: True when a text cell of the file has a dot decimal (8.88; the fraction is not exactly 3 digits) and no sheet has comma
    decimals. Then ',' is a thousands separator in the whole file (20,406 is 20406)."""
    if any(sheet_ro(rows) for rows in sheets_rows):
        return False
    return any(isinstance(v, str) and EN_DOT_DEC.fullmatch(v.strip()) for rows in sheets_rows for r in rows for v in r)


def en_numbers(vals):
    """Comma-thousands numbers (20,406; 1,234.5). Returns (type, parsed) or None. At least one cell has a comma group;
    all cells parse (without '-' and 'n/a', which become NULL)."""
    parsed, comma = [], False
    for v in vals:
        t = v.strip()
        if t.lower() in NULLISH:
            parsed.append(None); continue
        m = EN_NUM.fullmatch(t)
        if not m:
            return None
        comma = comma or ',' in t
        parsed.append(float(t.replace(',', '')))
    if not comma:
        return None
    ints = all(x is None or (x.is_integer() and abs(x) < 9e15) for x in parsed)
    return ('BIGINT' if ints else 'DOUBLE'), parsed


SCI_RE = re.compile(r'[-+]?\d+(?:\.\d+)?[eE][-+]?\d{1,3}')   # 1.436e-06
MIX_EN = re.compile(r'[-+]?\d{1,3}(?:,\d{3})+\.\d+')          # 219,981.30
MIX_RO = re.compile(r'[-+]?(?:\d{1,3}(?:\.\d{3})+|\d+),\d+')           # 1.656.603,96  800.000,00  700000,00  12,5
MIX_EN_INT = re.compile(r'[-+]?\d{1,3}(?:,\d{3})+')            # 20,406 (only in an English-format file)


def clean_numbers(vals, ro_file=False, en_file=False):
    """v5: a text column of numbers with a filler for an empty cell (-, n/a, IE), a space as thousands separator (12 345.60) or a unit
    after the number (1500 lei). vals: the non-empty cells. Returns (type, parsed) or None. A cell with a dot decimal and no group is read
    (not in a comma-decimal file: 6.130 is ambiguous there). A cell with a group and a decimal part (219,981.30; 1.656.603,96) or with a comma and
    1-2 or 4+ digits (700000,00) is read by its own shape, so one column can mix formats. All cells must parse. A column of fillers only is empty."""
    parsed, ints, real, changed = [], True, 0, False
    for v in vals:
        if isinstance(v, bool):
            return None
        if isinstance(v, (int, float)):
            if isinstance(v, float) and not math.isfinite(v):
                return None
            parsed.append(float(v)); real += 1
            ints = ints and float(v).is_integer() and abs(v) < 9e15
            continue
        if not isinstance(v, str):
            return None
        t = v.strip()
        if t.lower() in FILLER:
            parsed.append(None); changed = True; continue
        u = UNIT_TAIL.sub('', t)
        if u != t:
            changed = True
        if SPACE_THOUSANDS.fullmatch(u):
            u = re.sub(r'[ \u00a0\u202f]', '', u); changed = True
        if MIX_EN.fullmatch(u) and '.' in u:
            parsed.append(float(u.replace(',', ''))); real += 1; ints = False; changed = True
            continue
        if MIX_RO.fullmatch(u) and (',' in u and not re.search(r',\d{3}$', u)):   # `1,234` stays ambiguous
            f = float(u.replace('.', '').replace(',', '.'))
            parsed.append(f); real += 1; ints = ints and f.is_integer(); changed = True
            continue
        if en_file and not ro_file and MIX_EN_INT.fullmatch(u):
            parsed.append(float(u.replace(',', ''))); real += 1; ints = ints and abs(float(u.replace(',', ''))) < 9e15; changed = True
            continue
        if ro_file and '.' in u:
            return None
        if INT_RE.fullmatch(u):
            parsed.append(float(u)); real += 1
            ints = ints and abs(float(u)) < 9e15
        elif DEC_RE.fullmatch(u) or SCI_RE.fullmatch(u):
            parsed.append(float(u)); real += 1; ints = False
        else:
            return None
    if not changed:
        return None
    if not real:   # only dashes make an empty column; a column of `x` or `na` marks is data
        return ('VARCHAR', [None] * len(vals)) if all(isinstance(v, str) and v.strip() in DASHES for v in vals) else None
    return ('BIGINT' if ints else 'DOUBLE'), parsed


def typed_column(cells, ro_file=False, en_file=False):
    """(type, format, cells for the Parquet file, ambiguous). Empty cells stay empty. A Romanian number column becomes numbers.
    ro_file: the sheet uses comma decimals, so a text column with dot groups is read as thousands (6.130 is 6130).
    Without comma decimals, a text column whose values all look like 6.130 (one dot group) is ambiguous: it stays text
    (ambiguous=True) unless a value has two or more dot groups (1.234.567), which proves thousands."""
    trimmed = [v.strip() if isinstance(v, str) else v for v in cells]   # v5: no space, tab or no-break space at the start or end of a text cell
    STATS['trimmed_cells'] += sum(1 for a, b in zip(cells, trimmed) if a is not b and a != b)
    cells = trimmed
    vals = [v for v in cells if not empty(v)]
    t = column_type(vals)
    strs = vals and all(isinstance(v, str) for v in vals)
    if strs and en_file and not ro_file and t == 'VARCHAR':
        r = en_numbers(vals)
        if r:
            it = iter(r[1])
            return r[0], 'en_thousands', [None if empty(v) else next(it) for v in cells], False
    if strs and t in ('DOUBLE', 'VARCHAR', 'BIGINT'):
        s = [v.strip() for v in vals]
        r = ro_numbers(vals, force=ro_file) if ro_file or t == 'VARCHAR' else None
        if r is None and not ro_file and t == 'DOUBLE' and all(DOT3_ONE.fullmatch(x) or INT_RE.fullmatch(x) for x in s) \
                and any(DOT3_ONE.fullmatch(x) for x in s):
            return 'VARCHAR', '', cells, True
        if r is None and ro_file and t == 'DOUBLE':   # dot decimals in a comma-decimal file: do not guess
            return 'VARCHAR', '', cells, True
        if r:
            it = iter(r[2])
            return r[0], r[1], [None if empty(v) else next(it) for v in cells], False
    if t == 'VARCHAR' and vals and not any(isinstance(v, (dt.datetime, dt.date)) for v in vals):   # v5
        r = clean_numbers(vals, ro_file, en_file)
        if r:
            it = iter(r[1])
            return r[0], 'clean_number', [None if empty(v) else next(it) for v in cells], False
    return t, '', cells, False


# ---------------------------------------------------------------- tables from rows
def num_of(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str) and re.fullmatch(r'[-+]?\d+(\.\d+)?', v.strip()):
        return float(v)
    return None


def last_row_sums(data):
    """v5: the last row has no text cell, and at least two of its numbers (not zero) equal the sum of the same column above it."""
    last = data[-1]
    if any(not empty(v) and num_of(v) is None for v in last):
        return False
    hits = 0
    for c, v in enumerate(last):
        x = num_of(v)
        if x is None or x == 0:
            continue
        col = [num_of(r[c]) for r in data[:-1]]
        if sum(1 for y in col if y is not None) >= 3 and abs(sum(y for y in col if y is not None) - x) <= 1e-6 * max(1.0, abs(x)):
            hits += 1
    return hits >= 2 or (hits == 1 and sum(1 for v in last if not empty(v)) == 1)


def fill_down(data, total, c):
    """v5: fills the blank cells of column c (a category written once) with the value above. True when it filled.
    All must hold: every non-empty cell is text; at most FILL_MAX_DISTINCT values; the column has blank cells, and the first row has a value;
    each value (not the last one) is followed by a blank cell; 90% or more of the rows with a blank cell have data in another column.
    A totals row is never filled and ends the run of a value."""
    n = len(data)
    vals = [(i, r[c]) for i, r in enumerate(data) if not empty(r[c]) and not total[i]]
    if n < 3 or not vals or vals[0][0] != 0 or len(vals) == n:
        return False
    if any(not isinstance(v, str) or kind(v) != 's' for _, v in vals) or len({v.strip() for _, v in vals}) > FILL_MAX_DISTINCT:
        return False
    if any(not empty(data[i + 1][c]) and not total[i + 1] for i, _ in vals[:-1]):
        return False
    blank = [i for i, r in enumerate(data) if empty(r[c]) and not total[i]]
    if not blank:
        return False
    with_data = [i for i in blank if any(not empty(v) for k, v in enumerate(data[i]) if k != c)]
    if len(with_data) < 0.9 * len(blank):
        return False
    cur, ok, filled = None, set(with_data), False
    for i, r in enumerate(data):
        if total[i]:
            cur = None
        elif not empty(r[c]):
            cur = r[c]
        elif cur is not None and i in ok:
            r[c] = cur; filled = True
    return filled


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
        hfirst, hlast = t['header_row'], t['header_last']
        raw_w = t['ncols']
        data = [list(rows[i]) + [None] * (raw_w - len(rows[i])) if len(rows[i]) < raw_w else list(rows[i][:raw_w]) for i in t['data_idx']]
        total = [is_total_row(rows[i]) for i in t['data_idx']]   # v3: judged on the source row, before a merged value fills down
        if t.get('total_last') and total:
            total[-1] = True
        if len(data) >= 4 and not total[-1] and last_row_sums(data):   # v5: a last row without a label whose numbers add up the column above
            total[-1] = True
        pos = {i: k for k, i in enumerate(t['data_idx'])}
        for (r1, c1), (r2, c2) in merges:   # v3: a merged range that starts on a data row fills its value down
            if r2 > r1 and r1 in pos and c1 < raw_w:
                for r in range(r1 + 1, min(r2, t['end'] - 1) + 1):
                    if r in pos:
                        for c in range(c1, min(c2, raw_w - 1) + 1):
                            if not empty(rows[r1][c1]) and empty(data[pos[r]][c]):
                                data[pos[r]][c] = rows[r1][c1]
                                if 'merged_cells_filled' not in t['issues']:
                                    t['issues'].append('merged_cells_filled')
        for c in range(min(2, raw_w)):   # v5: categories written once, with blank cells under them and no merged range
            if fill_down(data, total, c):
                if 'implicit_fill_down' not in t['issues']:
                    t['issues'].append('implicit_fill_down')
        has_data = [any(not empty(r[c]) for r in data) for c in range(raw_w)]
        texts = header_texts(rows, hfirst, hlast, raw_w, merges, has_data) if hfirst is not None else [''] * raw_w
        keep = [c for c in range(raw_w) if texts[c] or has_data[c]]
        if len(keep) < raw_w:
            t['issues'].append('empty_columns')
        sparse_note = ''
        if hfirst is not None and raw_w >= SPARSE_MIN_COLS:   # v3: stray values under a blank header go to the notes
            stray = [c for c in keep if not texts[c] and sum(1 for r in data if not empty(r[c])) <= 1]
            if stray:
                sparse_note = 'columns with a blank header, moved here (column position: value): ' + '; '.join(
                    '%d: %s' % (c + 1, re.sub(r'\s+', ' ', str(next(r[c] for r in data if not empty(r[c])))).strip()[:200])
                    for c in stray if has_data[c])
                keep = [c for c in keep if c not in set(stray)]
                t['issues'].append('sparse_columns_dropped')
        cr = t.get('code_row')
        codes = [clean_header_text(cr[c]) if cr is not None and c < len(cr) else '' for c in keep]
        texts = [texts[c] for c in keep]
        cols = [[r[c] for r in data] for c in keep]
        if 'section_rows' in t['issues']:
            texts.append('section'); codes.append(''); cols.append(list(t['sections']))
        issues = sorted(set(t['issues']))
        notes = [n for n in t['notes'] if n] + ([sparse_note] if sparse_note else [])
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
        # v4: in a multi-row header the merged super-header joins each column text; only the last row counts
        multi = hlast is not None and hfirst is not None and hlast > hfirst
        ltexts = [x.split(' / ')[-1] for x in texts] if multi else texts
        if ltexts and (sum(len(x) for x in ltexts) / len(ltexts) > 50 or max(len(x) for x in ltexts) > (160 if multi else 120)):   # 113 correct tables have a 122-135 character leaf cell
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
        if t['header_row'] is not None and t['header_row'] - t['start'] > 5:
            pen('header_far_from_top', 0.1)
        if 'no_header' in issues:
            pen('no_header', 0.7)
        if 'code_row_header' in issues:
            pen('code_row_header', 0.3)
        out.append(dict(
            header_first=hfirst, header_last=hlast, first_data_row=t['data_start'], nrows=len(data), ncols=len(cols),
            sources=texts, names=unique_names(texts), codes=codes, cols=cols, issues=sorted(set(issues)), reasons=reasons,
            confidence=round(max(0.0, min(1.0, conf if 'no_header' not in issues else min(conf, 0.3), 0.5 if 'code_row_header' in issues else 1.0)), 2),
            total=total, notes=re.sub(r'\s+', ' ', ' | '.join(notes))[:2000]))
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
    """Rows of a CSV file as strings. DuckDB reads the file with the sniffed delimiter and with each delimiter of a fixed list;
    the most consistent result wins (modal width times the share of rows of that width). A sniff error does not stop the read:
    every read uses an explicit delimiter, all_varchar, strict_mode=false and null_padding. If DuckDB fails for all
    delimiters, the Python csv module reads the text."""
    import duckdb
    txt, enc = decode_text(open(path, 'rb').read())
    tmp = os.path.join(tmpdir, 'csv-decoded.csv')
    with open(tmp, 'w', encoding='utf-8', newline='') as fh:
        fh.write(txt)
    con = duckdb.connect()

    def read(delim):
        kw = dict(header=False, all_varchar=True, null_padding=True, ignore_errors=True, strict_mode=False, parallel=False, delimiter=delim)
        return [list(r) for r in con.read_csv(tmp, **kw).fetchall()]

    def read_py(delim):
        import io
        csv.field_size_limit(1 << 24)
        return [list(r) for r in csv.reader(io.StringIO(txt, newline=''), delimiter=delim)]

    def score(rows):
        """Modal width times the share of rows with that width: higher means a more consistent table."""
        c = collections.Counter(len(trim(r)) for r in rows if nonempty(r))
        if not c:
            return 0, 0
        w, k = max(c.items(), key=lambda kv: (kv[1], kv[0]))
        return w * k / sum(c.values()), w
    try:
        try:
            delim = con.execute('select Delimiter from sniff_csv(?)', [tmp]).fetchall()[0][0]
        except Exception as e:
            log.debug('  sniff_csv failed: %s', str(e)[:100]); delim = None
        cands = ([delim] if delim else []) + [d for d in [',', ';', '|', '^', '\t'] if d != delim]
        rows, best, chosen, reader = [], -1, None, 'duckdb'
        for d in cands:
            try:
                r2 = read(d)
            except Exception as e:
                log.debug('  delimiter %r failed: %s', d, str(e)[:80]); continue
            s2, w2 = score(r2)
            log.debug('  delimiter %r: modal width %d, score %.2f', d, w2, s2)
            if s2 > best and (w2 >= 2 or chosen is None):
                rows, best, chosen = r2, s2, d
        if chosen is None or best <= 0 or score(rows)[1] < 2:  # DuckDB failed, or found one column: try the Python csv module
            for d in cands:
                try:
                    r2 = read_py(d)
                except Exception as e:
                    log.debug('  python csv, delimiter %r failed: %s', d, str(e)[:80]); continue
                s2, w2 = score(r2)
                if s2 > best and w2 >= 2:
                    rows, best, chosen, reader = r2, s2, d, 'python'
        if chosen is None:
            raise ValueError('csv: no reader could read the file')
        recovered = 0
        if reader == 'duckdb':   # v5: DuckDB skips rows it cannot parse (ignore_errors); the Python csv module may read more of them
            try:
                py = read_py(chosen)
                have = sum(1 for r in rows if nonempty(r))
                got = sum(1 for r in py if nonempty(r))
                if got > have:
                    recovered, rows, reader = got - have, py, 'python'
            except Exception as e:
                log.debug('  python csv check failed: %s', str(e)[:80])
        log.debug('  csv encoding=%s delimiter=%r reader=%s rows=%d recovered=%d', enc, chosen, reader, len(rows), recovered)
        return rows, dict(encoding=enc, delimiter=chosen, reader=reader, recovered=recovered)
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
            w.writerow(['' if empty(v) else (to_text(v) if t == 'VARCHAR' else to_text(v).strip()) for v, t in zip(row, types)])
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
  issues varchar[], reasons varchar[], notes varchar, parquet_path varchar, total_rows integer);
create table if not exists columns(table_id varchar, position integer, source_text varchar, name varchar, type varchar,
  empty_share double, notes varchar, format varchar);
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
        sheets, anpm, recovered = [], None, 0
        if real in ('xlsx', 'xls', 'ods'):
            sheets = read_xl(path)
        elif real == 'text':
            rows, info = read_csv_rows(path, tmpdir)
            sheets = [('csv', rows, [])]
            recovered = info.get('recovered', 0)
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
            write_parquet(con, tmpdir, os.path.join(out, tp), names + ['_total'], cols + [[False] * len(anpm)], ['VARCHAR'] * len(names) + ['BOOLEAN'])
            tabs.append(dict(table_id='%s/anpm/0' % rid, sheet_index=0, sheet_name='anpm', table_index=0, header_first=None,
                             header_last=None, data_rows=len(anpm), columns=len(names), confidence=1.0, issues=[], reasons=[],
                             notes='', parquet_path=tp, total_rows=0, cols=[dict(position=i + 1, source_text=n, name=n, type='VARCHAR',
                                                                  empty_share=sum(1 for v in c if empty(v)) / len(c))
                                                              for i, (n, c) in enumerate(zip(names, cols))]))
            rec['status'] = 'ok'
        en_file = file_en([r for _, r, _ in sheets])
        for si, (sname, rows, merges) in enumerate(sheets):
            ro_file = sheet_ro(rows)
            log.debug('  sheet %d %r: %d rows, %d merged ranges', si, sname, len(rows), len(merges))
            for ti, t in enumerate(extract_tables(rows, merges)):
                if recovered:
                    t['issues'] = sorted(set(t['issues']) | {'csv_rows_recovered'})
                    STATS['csv_rows_recovered'] += recovered
                tc = [typed_column(c, ro_file, en_file) for c in t['cols']]
                if any(x[3] for x in tc):
                    t['issues'] = sorted(set(t['issues']) | {'ambiguous_number'})
                types = [x[0] for x in tc]
                tp = 'tables/%s/%d-%d.parquet' % (rid, si, ti)
                write_parquet(con, tmpdir, os.path.join(out, tp), t['names'] + ['_total'], [x[2] for x in tc] + [t['total']], types + ['BOOLEAN'])
                log.debug('  table %d-%d: header rows %s-%s, %d rows x %d cols, confidence %.2f, issues=%s reasons=%s',
                          si, ti, t['header_first'], t['header_last'], t['nrows'], t['ncols'], t['confidence'], t['issues'], t['reasons'])
                tabs.append(dict(table_id='%s/%d/%d' % (rid, si, ti), sheet_index=si, sheet_name=sname, table_index=ti,
                                 header_first=t['header_first'], header_last=t['header_last'], data_rows=t['nrows'],
                                 columns=t['ncols'], confidence=t['confidence'], issues=t['issues'], reasons=t['reasons'],
                                 notes=t['notes'], parquet_path=tp, total_rows=sum(t['total']),
                                 cols=[dict(position=i + 1, source_text=t['sources'][i], name=t['names'][i], type=types[i],
                                            empty_share=round(sum(1 for v in c if empty(v)) / max(1, len(c)), 4),
                                            notes=t['codes'][i], format=tc[i][1])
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
        con.execute('insert into tables values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    [t['table_id'], rid, t['sheet_index'], t['sheet_name'], t['table_index'], t['header_first'], t['header_last'],
                     t['data_rows'], t['columns'], t['confidence'], t['issues'], t['reasons'], t['notes'], t['parquet_path'], t['total_rows']])
        con.executemany('insert into columns values (?,?,?,?,?,?,?,?)',
                        [[t['table_id'], c['position'], c['source_text'], c['name'], c['type'], c['empty_share'], c.get('notes', ''), c.get('format', '')]
                         for c in t['cols']])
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
    stats['trimmed_cells'] = STATS['trimmed_cells']
    stats['csv_rows_recovered'] = STATS['csv_rows_recovered']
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
