"""P12a: kinds, tiers, translations and series for the tables of a parse-tables.py output.

Usage (needs duckdb):
  python3 enrich-catalog.py --parsed DIR --catalog data/data.gov.ro/datasets.jsonl [--keys-from OLD/series-keys.csv] [--debug]

Reads DIR/catalog.duckdb (read only) and the Parquet files. Writes DIR/enrich.duckdb (replaced on each run),
DIR/review-kinds.csv (one row for each tier-B and tier-C table, with its reasons) and
DIR/review-series.csv (one row for each series join with a match score under 0.95).
No network requests. Rules: docs/specs/P12-mcp.md.

enrich.duckdb:
  table_class(table_id, kind, tier, reasons, translation_of, language)
  series(series_id, organization, org_title, title, signature, column_names, members, first_period, last_period, view,
         weak_members, dup_periods, cols_added, cols_removed, cols_renamed, drift_examples, dup_content, repeated, materialized)
         series_id is a text key of 10 hex characters (P12a2): SHA-1 of the organization, the sheet key, the table index and the title words
         that all members share. It stays the same when enrich runs again or a member joins. With --keys-from a series also keeps the key of an
         earlier run when it holds half of that key's members, so older members can join. The view is `s_<key>`.
  series_members(series_id, table_id, period, period_source, issues, has_total, duplicate_of, content_hash)   has_total: the Parquet file has the column `_total`
         duplicate_of: table id of an older member with the same period and the same data rows; the series view leaves such a member out.
         issue `repeated_content`: a member of the period just before has the same data rows (3 or more rows; the later member gets the issue).
  series_columns(series_id, canonical, table_id, source_name, score)   source_name is NULL when the member lacks the column
DIR/series-keys.csv (series_id, table_id, first_seen): one row for each key and member. A later run reads it with --keys-from, so that a
series keeps its key when older members join (P12a3).
A series with 30 or more members (duplicates left out) is also written to DIR/series/s_<key>.parquet, sorted by period.
DIR/enrich-cache.json keeps the Parquet features and data hashes by (source sha256, parser version, table id); a second run reads it.
"""
import argparse, collections, csv, difflib, hashlib, json, logging, os, re, shutil, statistics, sys, time, unicodedata

import duckdb

log = logging.getLogger('enrich')

NUMERIC = ('BIGINT', 'DOUBLE')
SEQ_NAME = re.compile(r'^(nr_?crt|nr|crt|no|nr_curent|index)(_\d+)?$')
GENERIC_NAME = re.compile(r'^col_\d+$')
MATCH_MIN = 0.85          # two column names match at this score or more
JOIN_FRACTION = 0.6       # two tables join a series when this share of their columns match
REVIEW_BELOW = 0.95       # a join under this score goes to review-series.csv
TITLE_SIM = 0.5           # token overlap of two dataset titles, period words removed
MAT_MIN = 30              # a series with this many members or more is written to one Parquet file
FEATURE_VERSION = 4       # raise it when `analyse` changes: the cache entries of the old version are not used


def strip_accents(s):
    return ''.join(ch for ch in unicodedata.normalize('NFD', s) if unicodedata.category(ch) != 'Mn')


def fold(s):
    return strip_accents((s or '').lower())


# ---------------------------------------------------------------- language
EN_WORDS = set('''the of and with for by from is are on at or code name type description country countries number value year month goods
sale purchase trade return replacement change ownership direct private consumers transaction transactions sea rail road air free ship carrier
county city region date period unit units total_ delivery terms outright except including incl actual financial compensation involving
nature report annual results list table'''.split())
RO_WORDS = set('''de si cu pentru din prin sau ale al la pe cod denumire tara judet numar data persoane unitate comuna localitate
maritim feroviar rutier aerian franco transportator vasului fabrica achizitie vanzare definitiva exceptand comertul consumatorii
tranzactii bunuri schimb proprietate compensatii returnari inlocuiri gratuit semnificatie nomenclator raport anual rezultate lista
tabel'''.split())
WORD = re.compile(r'[^\W\d_]+', re.U)
DIACRITICS = set('ăâîșşțţĂÂÎȘŞȚŢ')


def lang_scores(header_texts, cells):
    en = ro = 0
    for weight, texts in ((2, header_texts), (1, cells)):
        for t in texts:
            for w in WORD.findall(t):
                lw = w.lower()
                if any(ch in DIACRITICS for ch in lw):
                    ro += weight
                f = strip_accents(lw)
                if f in EN_WORDS:
                    en += weight
                elif f in RO_WORDS:
                    ro += weight
    return en, ro


def guess_language(header_texts, cells):
    en, ro = lang_scores(header_texts, cells)
    if en >= 3 and ro >= 3 and min(en, ro) / max(en, ro) > 0.35:
        return 'mixed'
    if en >= 2 and en > 1.5 * ro:
        return 'en'
    return 'ro'


# ---------------------------------------------------------------- features, kinds, tiers
def median_len(vals):
    return statistics.median([len(str(v)) for v in vals]) if vals else 0


def is_counter(vals):
    """True when the text values are 1, 2, 3 ... or "1.", "2." ... (a row counter, not a code)."""
    nums = []
    for v in vals:
        m = re.fullmatch(r'\s*(\d+)\.?\s*', str(v))
        if not m:
            return False
        nums.append(int(m.group(1)))
    return len(nums) >= 3 and all(b - a == 1 for a, b in zip(nums, nums[1:]))


THOUSANDS = re.compile(r'\s*\d{1,3}([.,]\d{3})+\s*$')
DATE_COL = re.compile(r'^c_(19|20)\d\d(_\d\d)*$')
DATA_NAME = re.compile(r'^[a-z]{1,2}(_\d+)+$')                    # c_91, r_3168: a header cell that is a data value (a header taken from a data row)
DAMAGED = re.compile(r'[^\W\d_]\?[^\W\d_]|\ufffd')            # a `?` or U+FFFD inside a word: a lost letter
MONEY = re.compile(r'\s*[-+]?\d{3,}[.,]\d+\s*$')                 # 210519.75: an amount; a code such as 1.1 does not match
NULLISH_TEXT = {'-', '--', 'n/a', 'na', 'x', '..', '...', '\u2013', '\u2014'}


def analyse(cols, rows, has_total=False):
    """cols: [{name, type, empty_share}]; rows: sample tuples. Returns the features that the kind rules use."""
    n = len(rows)
    f = {'n_sample': n, 'code': None, 'labels': 0, 'measures': 0, 'dates': 0, 'text_len': 0, 'totals': 0}
    per = []
    for i, c in enumerate(cols):
        vals = [r[i] for r in rows if i < len(r) and r[i] is not None and str(r[i]).strip() != '']
        per.append({'vals': vals, 'distinct': len({str(v).strip() for v in vals})})
    # a code column: short unique values, in the first three columns, not a row counter
    for i, c in enumerate(cols[:2]):
        p = per[i]
        if SEQ_NAME.match(c['name']) or c['type'] not in ('VARCHAR', 'BIGINT') or n < 3:
            continue
        if c['type'] == 'VARCHAR' and is_counter(p['vals']):
            continue
        if len(p['vals']) >= 0.8 * n and p['distinct'] >= 0.98 * len(p['vals']) and median_len(p['vals']) <= 16:
            f['code'] = i
            break
    code_set = {str(v).strip() for v in per[f['code']]['vals']} if f['code'] is not None else set()
    strings = []
    for i, c in enumerate(cols):
        p = per[i]
        if c['type'] in ('DATE', 'TIMESTAMP'):
            f['dates'] += 1
        if c['type'] == 'VARCHAR':
            strings += [str(v) for v in p['vals']]
            if i != f['code'] and len(p['vals']) >= 0.5 * n and median_len(p['vals']) >= 3:
                f['labels'] += 1
        elif c['type'] in NUMERIC and i != f['code'] and not SEQ_NAME.match(c['name']):
            if not (code_set and {str(v).strip() for v in p['vals']} == code_set):
                f['measures'] += 1
    f['text_len'] = median_len(strings)
    f['text_numbers'] = sum(1 for i, c in enumerate(cols) if c['type'] == 'VARCHAR' and len(per[i]['vals']) >= 3
                            and sum(1 for v in per[i]['vals'] if THOUSANDS.match(str(v))) >= 0.5 * len(per[i]['vals']))
    f['date_cols'] = sum(1 for c in cols if DATE_COL.match(c['name']))
    # P12a2 features. A name alone is no reason: each rule looks at what the column holds.
    f['period_cols'] = sum(1 for c in cols if c.get('source_text') and c['type'] in NUMERIC + ('VARCHAR',) and parse_period(c['source_text'][:80]))   # years, quarters or months as column headers
    f['data_names'] = sum(1 for c in cols if DATA_NAME.match(c['name']) and not DATE_COL.match(c['name']))
    f['damaged'] = sum(1 for c in cols if DAMAGED.search(c.get('source_text') or ''))
    f['amount_text'] = 0                  # text columns that hold amounts (a stray dash or note made them text)
    f['lost_header'] = 0                  # generic col_N columns that hold data (not a counter, not a single note)
    f['blank_lead'] = 0                   # text columns among the first two that are mostly blank (P12a3: was three; a sparse status column in third place is data, as in the registers of associations) (a merged cell was not filled down)
    for i, c in enumerate(cols):
        p = per[i]
        share = len(p['vals']) / n if n else 0
        if c['type'] == 'VARCHAR' and len(p['vals']) >= 3:
            ok = sum(1 for v in p['vals'] if MONEY.match(str(v)) or str(v).strip().lower() in NULLISH_TEXT)
            if ok >= 0.8 * len(p['vals']) and any(MONEY.match(str(v)) for v in p['vals']):
                f['amount_text'] += 1
        if GENERIC_NAME.match(c['name']) and share >= 0.3 and not is_counter(p['vals']) and p['distinct'] > 1:
            f['lost_header'] += 1
        if i < 2 and c['type'] == 'VARCHAR' and 0 < len(p['vals']) and share < 0.4 and n >= 5 and len(cols) >= 4:
            f['blank_lead'] += 1
    f['numeric_share'] = sum(1 for c in cols if c['type'] in NUMERIC) / max(1, len(cols))
    tot = 0
    for r in rows:
        if has_total:                       # `_total` is the column after the catalog columns
            tot += 1 if len(r) > len(cols) and r[len(cols)] is True else 0
        else:
            for v in r[:2]:
                if isinstance(v, str) and re.match(r'\s*(sub)?total\b', fold(v)):
                    tot += 1
                    break
    f['totals'] = tot
    return f


def classify_kind(t, f):
    """t: catalog row (issues, data_rows, columns, confidence, empty). Returns (kind, reasons)."""
    iss = set(t['issues'] or [])
    if iss & {'transposed', 'years_as_columns'}:
        return 'layout', ['layout: issue ' + ','.join(sorted(iss & {'transposed', 'years_as_columns'}))]
    if 'no_header' in iss:
        return 'fragment', ['fragment: no header']
    if f['date_cols'] >= 5:
        return 'layout', ['layout: %d columns are dates' % f['date_cols']]
    if f['period_cols'] >= 5:
        return 'layout', ['layout: %d column headers are periods (years, quarters or months)' % f['period_cols']]
    if 'single_row' in iss or t['data_rows'] <= 2:
        return 'fragment', ['fragment: %d data rows' % t['data_rows']]
    if t['columns'] >= 200 and t['empty'] > 0.5:
        return 'fragment', ['fragment: %d columns, %.0f%% empty cells' % (t['columns'], 100 * t['empty'])]
    if f['totals'] >= 3 and f['totals'] >= 0.5 * f['n_sample']:   # P12a3: was 5%; subtotal rows are marked in `_total` now, so a table with group subtotals is data
        return 'layout', ['layout: %d totals rows in %d sampled rows' % (f['totals'], f['n_sample'])]
    if f['text_len'] > 60 and f['numeric_share'] <= 0.34:
        return 'text', ['text: median text length %d, %.0f%% number columns' % (f['text_len'], 100 * f['numeric_share'])]
    if t['data_rows'] >= 5 and f['code'] is not None and f['labels'] >= 1 and f['measures'] == 0 and f['dates'] == 0 and t['columns'] <= 10:
        return 'lookup', ['lookup: code column %d, %d label columns, no measures' % (f['code'] + 1, f['labels'])]
    return 'data', []


def classify_tier(t, kind, f):
    """Returns (tier, reasons)."""
    c, rows, cols = t['confidence'], t['data_rows'], t['columns']
    iss = set(t['issues'] or [])
    if kind == 'fragment':
        return 'C', ['C: fragment']
    if c < 0.5:
        return 'C', ['C: confidence %.2f is under 0.5' % c]
    if rows < 3:
        return 'C', ['C: %d data rows' % rows]
    if cols >= 200:
        return 'B', ['B: %d columns' % cols]
    if kind in ('text', 'layout'):
        return 'B', ['B: kind %s' % kind]
    if c < 0.7:
        return 'B', ['B: confidence %.2f is under 0.7' % c]
    if f['data_names'] >= 2:
        return 'B', ['B: %d header cells look like data values (header taken from a data row)' % f['data_names']]
    if f['damaged']:
        return 'B', ['B: %d header cells have a lost letter (? or U+FFFD in a word)' % f['damaged']]
    if f['lost_header']:
        return 'B', ['B: %d columns hold data but have no header (col_N)' % f['lost_header']]
    if f['amount_text']:
        return 'B', ['B: %d columns hold amounts as text' % f['amount_text']]
    if f['blank_lead']:
        return 'B', ['B: %d leading text columns are mostly blank (a merged cell was not filled)' % f['blank_lead']]
    if 'ambiguous_number' in iss:
        return 'B', ['B: ambiguous numbers (comma or point)']
    if f['text_numbers']:
        return 'B', ['B: %d columns hold numbers as text (thousands separators)' % f['text_numbers']]
    return 'A', ['A: confidence %.2f, kind %s, %d rows, %d columns' % (c, kind, rows, cols)]


# ---------------------------------------------------------------- periods
MONTHS = {'ianuarie': 1, 'februarie': 2, 'martie': 3, 'aprilie': 4, 'mai': 5, 'iunie': 6, 'iulie': 7, 'august': 8, 'septembrie': 9,
          'octombrie': 10, 'noiembrie': 11, 'decembrie': 12,
          'january': 1, 'february': 2, 'march': 3, 'april': 4, 'may': 5, 'june': 6, 'july': 7, 'september': 9, 'october': 10,
          'november': 11, 'december': 12}
SHORT = {'ian': 1, 'feb': 2, 'mar': 3, 'apr': 4, 'iun': 6, 'iul': 7, 'aug': 8, 'sep': 9, 'sept': 9, 'oct': 10, 'nov': 11, 'dec': 12}
ROMAN = {'i': 1, 'ii': 2, 'iii': 3, 'iv': 4, '1': 1, '2': 2, '3': 3, '4': 4}
M_FULL = '|'.join(sorted(MONTHS, key=len, reverse=True))
M_SHORT = '|'.join(sorted(SHORT, key=len, reverse=True))
YEAR = r'((?:19[89]\d|20[0-4]\d))'
RE_DMY = re.compile(r'(?<!\d)(\d{1,2})[./-](\d{1,2})[./-]' + YEAR + r'(?!\d)')
RE_YMD = re.compile(r'(?<!\d)' + YEAR + r'[./-](\d{1,2})[./-](\d{1,2})(?!\d)')
RE_D_MONTH_Y = re.compile(r'(?<!\d)(\d{1,2})\s+(' + M_FULL + r')\s+' + YEAR + r'(?!\d)')
RE_MONTH_Y = re.compile(r'\b(' + M_FULL + r')\b[\s,.\-/_]*' + YEAR + r'(?!\d)')
RE_Y_MONTH = re.compile(YEAR + r'[\s,.\-/_]*\b(' + M_FULL + r')\b')
RE_SHORT_Y = re.compile(r'\b(' + M_SHORT + r')\b\.?[\s,.\-/_]*' + YEAR + r'(?!\d)')
RE_MM_Y = re.compile(r'(?<![\d.])(0?[1-9]|1[0-2])[./](' + YEAR[1:-1] + r')(?!\d)')
RE_MONTH_ONLY = re.compile(r'\b(' + M_FULL + r')\b')
Q = r'(?:trimestrul|trimestru|trim|tr|t|q)\.?\s*(iv|iii|ii|i|[1-4])\b'
RE_QUARTER = re.compile(r'(?<![a-z])' + Q)
RE_SEM = re.compile(r'\b(?:semestrul|semestru|sem)\.?\s*(ii|i|[12])\b|\bs([12])\b')
RE_LUNI = re.compile(r'\b(3|6|9|12)\s+luni\b')
RE_YEAR = re.compile(r'(?<![\d.])' + YEAR + r'(?![\d])')
RE_YEAR_RANGE = re.compile(YEAR + r'\s*[-–/]\s*(?:' + YEAR + r'|prezent|present)')
# the period words that the title key and the series title drop
RE_STRIP = re.compile(r'(\(\s*(?:19|20)?\d{0,2}\s*[-–]\s*(?:prezent|present|(?:19|20)\d\d)?\s*\)|' + RE_DMY.pattern + '|' + RE_YMD.pattern + '|' + RE_D_MONTH_Y.pattern + '|\\b(?:' + M_FULL + r')\b|\b(?:trimestrul|trimestru|trim|semestrul|semestru|luna|anul|an)\b\.?'
                      r'|(?<![a-z])(?:t|tr|q|s)\.?\s*(?:iv|iii|ii|i|[1-4])\b|\b\d+\s+luni\b|(?<![\d.])(?:19[89]\d|20[0-4]\d)(?!\d))', re.I)


def valid_day(y, m, d):
    return 1 <= m <= 12 and 1 <= d <= 31


def parse_period(text):
    """Returns (year, month, day, quarter, semester) with None for what the text does not give; the finest period only."""
    s = fold(text).replace('_', ' ')
    if not s:
        return None
    m = RE_YMD.search(s)
    if m and valid_day(int(m.group(1)), int(m.group(2)), int(m.group(3))):
        return int(m.group(1)), int(m.group(2)), int(m.group(3)), None, None
    m = RE_DMY.search(s)
    if m and valid_day(int(m.group(3)), int(m.group(2)), int(m.group(1))):
        return int(m.group(3)), int(m.group(2)), int(m.group(1)), None, None
    m = RE_D_MONTH_Y.search(s)
    if m:
        return int(m.group(3)), MONTHS[m.group(2)], int(m.group(1)), None, None
    m = RE_MONTH_Y.search(s)
    if m:
        return int(m.group(2)), MONTHS[m.group(1)], None, None, None
    m = RE_Y_MONTH.search(s)
    if m:
        return int(m.group(1)), MONTHS[m.group(2)], None, None, None
    m = RE_SHORT_Y.search(s)
    if m:
        return int(m.group(2)), SHORT[m.group(1)], None, None, None
    m = RE_MM_Y.search(s)
    if m:
        return int(m.group(2)), int(m.group(1)), None, None, None
    year = None
    if not RE_YEAR_RANGE.search(s):
        ys = {int(y) for y in RE_YEAR.findall(s)}
        if len(ys) == 1:
            year = ys.pop()
    m = RE_QUARTER.search(s)
    if m:
        return year, None, None, ROMAN[m.group(1)], None
    m = RE_SEM.search(s)
    if m:
        return year, None, None, None, ROMAN.get(m.group(1) or m.group(2))
    m = RE_LUNI.search(s)
    if m and m.group(1) in ('3', '6'):
        return (year, None, None, 1, None) if m.group(1) == '3' else (year, None, None, None, 1)
    m = RE_MONTH_ONLY.search(s)
    if m:
        return year, MONTHS[m.group(1)], None, None, None
    if year:
        return year, None, None, None, None
    return None


def fmt_period(p):
    y, mo, d, q, sem = p
    if mo and d:
        return '%04d-%02d-%02d' % (y, mo, d)
    if mo:
        return '%04d-%02d' % (y, mo)
    if q:
        return '%04d-Q%d' % (y, q)
    if sem:
        return '%04d-S%d' % (y, sem)
    return '%04d' % y


def grain(p):
    return 0 if p[2] else 1 if p[1] else 2 if p[3] else 3 if p[4] else 4


def extract_period(sources, created=None):
    """sources: [(name, text)] in the order resource_name, dataset_title, sheet_name, file_name.
    Returns (period, source). The first source with a year wins; a finer period of the same year can replace a year-only one.
    A month, quarter or semester without a year takes the year of the winner. The fallback is `created` (weak)."""
    parsed = [(n, parse_period(t)) for n, t in sources]
    parsed = [(n, p) for n, p in parsed if p]
    win = next(((n, p) for n, p in parsed if p[0]), None)
    if win:
        n, p = win
        if grain(p) == 4:
            for n2, p2 in parsed:
                if grain(p2) < 4 and p2[0] in (None, p[0]):
                    n, p = n2, (p[0],) + p2[1:]
                    break
        return fmt_period(p), n
    if created:
        return str(created)[:7], 'created'
    return None, None


def strip_period(text):
    s = RE_STRIP.sub(' ', (text or '').replace('_', ' '))
    s = re.sub(r'[\s,;:/\\_]+', ' ', s)
    s = re.sub(r'\(\s*\)', '', s)
    s = re.sub(r'^[\s\-–()]+|[\s\-–(]+$', '', s).strip()
    return re.sub(r'\s+(?:i|ii|iii|iv)$', '', s, flags=re.I)


# ---------------------------------------------------------------- column matching
SUFFIXES = ('ului', 'ilor', 'elor', 'ele', 'ile', 'lor', 'ul', 'le', 'ii', 'uri', 'e')


def stem(w):
    for suf in SUFFIXES:
        if w.endswith(suf) and len(w) - len(suf) >= (4 if suf == 'e' else 3):
            return w[:-len(suf)]
    return w


def norm_tokens(name):
    """Tokens of a column name: no diacritics, no years or month names, Romanian article and plural endings cut."""
    toks = [t for t in re.split(r'[^a-z0-9]+', fold(name)) if t]
    keep = [stem(t) for t in toks if not re.fullmatch(YEAR[1:-1].replace('(?:', '(?:'), t) and t not in MONTHS]
    return tuple(keep) if keep else tuple(toks)


_score_cache = {}


def score_names(a, b):
    """a, b: token tuples. 1.0 for equal; else the larger of token overlap and string similarity; 0 under MATCH_MIN."""
    if a == b:
        return 1.0
    key = (a, b)
    if key in _score_cache:
        return _score_cache[key]
    sa, sb = set(a), set(b)
    jac = len(sa & sb) / len(sa | sb) if sa | sb else 0.0
    x, y = ''.join(a), ''.join(b)           # without separators: a garbled letter (populaţie read as popula_ie) costs one character
    sm = difflib.SequenceMatcher(None, x, y, autojunk=False)
    ratio = sm.ratio() if sm.real_quick_ratio() >= MATCH_MIN and sm.quick_ratio() >= MATCH_MIN else 0.0
    s = max(jac, ratio)
    s = s if s >= MATCH_MIN else 0.0
    _score_cache[key] = _score_cache[(b, a)] = s
    return s


def match_columns(a, b):
    """a, b: lists of token tuples. Greedy one-to-one match, best score first, then the nearest position.
    Returns a list of (i, j, score)."""
    cand = []
    by_b = collections.defaultdict(list)
    for j, y in enumerate(b):
        by_b[y].append(j)
    for i, x in enumerate(a):
        if x in by_b:
            for j in by_b[x]:
                cand.append((-1.0, abs(i - j), i, j))
        else:
            for j, y in enumerate(b):
                s = score_names(x, y)
                if s:
                    cand.append((-s, abs(i - j), i, j))
    cand.sort()
    ua, ub, out = set(), set(), []
    for ns, _, i, j in cand:
        if i in ua or j in ub:
            continue
        ua.add(i)
        ub.add(j)
        out.append((i, j, -ns))
    return out


def is_aux(name):
    return name.startswith('_') or name == 'section'


def join_score(a, b):
    """a, b: lists of (name, tokens). Returns (score, matched) over the columns that are not auxiliary."""
    ta = [x[1] for x in a if not is_aux(x[0])]
    tb = [x[1] for x in b if not is_aux(x[0])]
    if not ta or not tb:
        return 0.0, 0
    m = match_columns(ta, tb)
    return sum(s for _, _, s in m) / max(len(ta), len(tb)), len(m)


# ---------------------------------------------------------------- loading
def load_datasets(path):
    pk, rs = {}, {}
    with open(path) as fh:
        for line in fh:
            p = json.loads(line)
            o = p.get('organization') or {}
            pk[p['id']] = {'title': p.get('title') or '', 'org_name': o.get('name'), 'org_title': o.get('title')}
            for x in p.get('resources', []):
                url = x.get('url') or x.get('datagovro_download_url') or ''
                fn = os.path.splitext(os.path.basename(url.split('?')[0]))[0]
                rs[x['id']] = {'name': x.get('name') or '', 'file': re.sub(r'[_]+', ' ', fn), 'created': x.get('created')}
    return pk, rs


def load_tables(cat):
    q = ("select t.table_id, t.resource_id, t.sheet_index, t.sheet_name, t.table_index, t.data_rows, t.columns, t.confidence, "
         "t.issues, t.parquet_path, r.package_id, r.organization, r.sha256, r.parser_version, "
         "(select coalesce(avg(empty_share), 0) from columns c where c.table_id = t.table_id) as empty "
         "from tables t join resources r using (resource_id) order by t.table_id")
    cur = cat.execute(q)
    names = [d[0] for d in cur.description]
    tabs = [dict(zip(names, r)) for r in cur.fetchall()]
    colmap = collections.defaultdict(list)
    for tid, pos, src, name, typ, es in cat.execute('select table_id, position, source_text, name, type, empty_share from columns order by table_id, position').fetchall():
        colmap[tid].append({'name': name, 'type': typ, 'empty_share': es, 'source_text': src or ''})
    return tabs, colmap


def sample(con, path, limit=300):
    try:
        cur = con.execute("select * from read_parquet('%s') limit %d" % (path.replace("'", "''"), limit))
        has_total = cur.description[-1][0] == '_total'      # parser v3: the last column marks the totals rows; the catalog does not list it
        return has_total, cur.fetchall()
    except duckdb.Error as e:
        log.warning('cannot read %s: %s', path, str(e).split('\n')[0])
        return False, []


# ---------------------------------------------------------------- translations
def link_translations(tabs, lang, cells):
    by_res = collections.defaultdict(list)
    for t in tabs:
        by_res[t['resource_id']].append(t)
    out = {}
    for res, ts in by_res.items():
        if len(ts) < 2:
            continue
        shapes = collections.defaultdict(list)
        for t in ts:
            shapes[(t['data_rows'], t['columns'])].append(t)
        for group in shapes.values():
            en = [t for t in group if lang[t['table_id']] == 'en']
            ro = [t for t in group if lang[t['table_id']] == 'ro']
            taken = set()
            for e in en:
                best = None
                for r in ro:
                    if r['table_id'] in taken:
                        continue
                    a, b = cells[e['table_id']], cells[r['table_id']]
                    ov = len(a & b) / len(a | b) if a | b else 0
                    key = (ov, -abs(e['sheet_index'] * 100 + e['table_index'] - r['sheet_index'] * 100 - r['table_index']))
                    if best is None or key > best[0]:
                        best = (key, r)
                if best:
                    out[e['table_id']] = best[1]['table_id']
                    taken.add(best[1]['table_id'])
    return out


# ---------------------------------------------------------------- series
def title_tokens(title):
    toks = [stem(t) for t in re.split(r'[^a-z0-9]+', fold(strip_period(title))) if len(t) >= 3 and not t.isdigit()]
    return frozenset(toks)


def sheet_key(name):
    """The sheet name without period words: 'Ianuarie' and 'tr IV 2023' give '', 'RO-MD' gives 'ro md', '2' gives '2'."""
    return ' '.join(re.split(r'[^a-z0-9]+', fold(strip_period(name)))).strip()


def similar_titles(a, b):
    if not a and not b:
        return True
    return len(a & b) / len(a | b) >= TITLE_SIM if a | b else True


class UF:
    def __init__(self):
        self.p = {}

    def find(self, x):
        while self.p.setdefault(x, x) != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


def build_series(elig, colmap, ds, rs, pk):
    """elig: tables that may join a series. Returns (series list, review rows).
    A series: dict(org, members=[table ids], joins=[(tid_a, tid_b, score, matched)])."""
    toks = {t['table_id']: [(c['name'], norm_tokens(c['name'])) for c in colmap[t['table_id']]] for t in elig}
    # unit = organization + sheet key + similar dataset titles (greedy, first member as the representative)
    units = collections.defaultdict(list)
    for t in elig:
        units[(t['organization'] or '', sheet_key(t['sheet_name'] or ''), t['table_index'])].append(t)
    uf = UF()
    joins = {}
    for (org, sk, ti), ts in units.items():
        clusters = []        # [(title tokens, [tables])]
        for t in ts:
            tt = title_tokens(pk.get(t['package_id'], {}).get('title', ''))
            for c in clusters:
                if similar_titles(c[0], tt):
                    c[1].append(t)
                    break
            else:
                clusters.append((tt, [t]))
        for _, members in clusters:
            classes = collections.defaultdict(list)     # exact signature -> tables
            for t in members:
                classes[tuple(x[1] for x in toks[t['table_id']] if not is_aux(x[0]))].append(t)
            reps = list(classes.items())
            for sig, ts2 in reps:
                for a in ts2[1:]:
                    uf.union(ts2[0]['table_id'], a['table_id'])
            for i in range(len(reps)):
                for j in range(i + 1, len(reps)):
                    (sa, ta), (sb, tb) = reps[i], reps[j]
                    if min(len(sa), len(sb)) < 2 or min(len(sa), len(sb)) < JOIN_FRACTION * max(len(sa), len(sb)):
                        continue
                    sc, n = join_score(toks[ta[0]['table_id']], toks[tb[0]['table_id']])
                    if n >= 2 and n >= JOIN_FRACTION * max(len(sa), len(sb)):
                        uf.union(ta[0]['table_id'], tb[0]['table_id'])
                        joins[(ta[0]['table_id'], tb[0]['table_id'])] = (sc, n)
    groups = collections.defaultdict(list)
    for t in elig:
        groups[uf.find(t['table_id'])].append(t)
    return [g for g in groups.values() if len(g) >= 2], joins, toks


def canonical_columns(members, colmap, toks):
    """members: tables in period order (oldest first). Returns (canon list, rows) where canon is the ordered list of
    (canonical name, {table_id: (source name, score)}) and rows are the series_columns rows."""
    groups = []            # {'rep': tokens, 'src': {tid: (name, score)}}
    for t in members:
        tid = t['table_id']
        cols = toks[tid]
        reps = [g['rep'] for g in groups]
        m = match_columns([x[1] for x in cols], reps) if groups else []
        used = set()
        for i, j, s in m:
            groups[j]['src'][tid] = (cols[i][0], s)
            groups[j]['rep'] = cols[i][1]          # the newest form is the representative
            used.add(i)
        for i, (name, tk) in enumerate(cols):
            if i not in used:
                groups.append({'rep': tk, 'src': {tid: (name, 1.0)}})
    newest = [t['table_id'] for t in members][::-1]
    order = {tid: k for k, tid in enumerate(newest)}
    canon = []
    for g in groups:
        cnt = collections.Counter(n for n, _ in g['src'].values())
        top = max(cnt.values())
        # most frequent form; the newest member breaks a tie
        name = next(g['src'][tid][0] for tid in sorted(g['src'], key=order.get) if cnt[g['src'][tid][0]] == top)
        newest_pos = min(order[tid] for tid in g['src'])
        canon.append((name, g, newest_pos))
    # order: the columns of the newest member first (in its order), then the others
    pos_in = {}
    for tid in newest:
        for i, (name, _) in enumerate(toks[tid]):
            pos_in.setdefault(tid, {})[name] = i
    def sortkey(item):
        name, g, npos = item
        tid = newest[npos]
        return (npos, pos_in[tid].get(g['src'][tid][0], 0))
    canon.sort(key=sortkey)
    seen, out = collections.Counter(), []
    for name, g, _ in canon:
        seen[name] += 1
        out.append((name if seen[name] == 1 else '%s_%d' % (name, seen[name]), g))
    return out


# ---------------------------------------------------------------- cache, data hashes, series keys, duplicates, materialized series
def cache_key(t):
    """The Parquet file of a table follows from the source file (sha256), the parser version and the table id."""
    return '%s|%s|%s|%s|%s' % (t.get('sha256'), t.get('parser_version'), t['table_id'], t['data_rows'], t['columns'])


def load_cache(parsed):
    try:
        with open(os.path.join(parsed, 'enrich-cache.json')) as fh:
            c = json.load(fh)
        if c.get('version') == FEATURE_VERSION:
            return c['items']
    except (OSError, ValueError, KeyError):
        pass
    return {}


def save_cache(parsed, items):
    path = os.path.join(parsed, 'enrich-cache.json')
    with open(path + '.tmp', 'w') as fh:
        json.dump({'version': FEATURE_VERSION, 'items': items}, fh)
    os.replace(path + '.tmp', path)


def content_hash(con, path, has_total):
    """Hash of the data rows (values only, row order does not count; the `_total` mark is not part of the data). None for an empty table."""
    sel = '* exclude (_total)' if has_total else '*'
    try:
        n, h = con.execute("select count(*), sum(hash(t)::hugeint) from (select %s from read_parquet('%s')) t" % (sel, path.replace("'", "''"))).fetchone()
    except duckdb.Error as e:
        log.warning('cannot hash %s: %s', path, str(e).split('\n')[0])
        return None
    return hashlib.sha1(('%d:%s' % (n, h)).encode()).hexdigest()[:16] if n else None


def mark_duplicates(mem, rs):
    """mem: members in period order, with 'hash'. Same period and same hash: the newer member (resource `created`) gets dup_of.
    Then `duplicate_period` for the other members of one period, and `repeated_content` for a member with the hash of a member of the period just before."""
    for m in mem:
        if not m['period']:
            m['issues'].append('no_period')
    groups = collections.defaultdict(list)
    for m in mem:
        if m['period'] and m['hash']:
            groups[(m['period'], m['hash'])].append(m)
    for g in groups.values():
        if len(g) > 1:
            g.sort(key=lambda m: (rs.get(m['t']['resource_id'], {}).get('created') or '', m['t']['table_id']))
            for m in g[1:]:
                m['dup_of'] = g[0]['t']['table_id']
    live = [m for m in mem if not m['dup_of']]
    seen = collections.Counter(m['period'] for m in live if m['period'])
    for m in live:
        if m['period'] and seen[m['period']] > 1:
            m['issues'].append('duplicate_period')
    # P12a3: `repeated_content` = the same data rows as a member of the period just before (the publisher posted the previous file again).
    # m['rep_any'] (not stored) = the same rows as any earlier period; P13 reads its count from the run statistics.
    by_period = collections.defaultdict(set)
    for m in live:
        if m['period'] and m['hash'] and m['t']['data_rows'] >= 3:
            by_period[m['period']].add(m['hash'])
    periods = sorted({m['period'] for m in live if m['period']})
    seen = set()
    prev_of = {p: (periods[i - 1] if i else None) for i, p in enumerate(periods)}
    cum = {}
    for p in periods:                                  # hashes of all periods before p
        cum[p] = set(seen)
        seen |= by_period.get(p, set())
    for m in live:
        if m['period'] and m['hash'] and m['t']['data_rows'] >= 3:
            prev = prev_of[m['period']]
            m['rep_any'] = m['hash'] in cum[m['period']]
            if prev is not None and m['hash'] in by_period.get(prev, ()):
                m['issues'].append('repeated_content')


def series_key(org, sheet, table_index, title_words, extra=''):
    raw = '|'.join([org, sheet, str(table_index), ' '.join(sorted(title_words)), extra])
    return hashlib.sha1(raw.encode()).hexdigest()[:10]


def load_old_keys(path):
    """series-keys.csv of an earlier run: {key: (first_seen, set of table ids)}. first_seen may be empty (a file made from an old enrich.duckdb)."""
    old = {}
    with open(path, newline='') as fh:
        for r in csv.DictReader(fh):
            e = old.setdefault(r['series_id'], [r.get('first_seen') or '', set()])
            e[1].add(r['table_id'])
    return {k: (v[0], v[1]) for k, v in old.items()}


KEEP_SHARE = 0.5          # a new series takes an old key when it holds this share of the old members


def assign_keys(series, pk, colmap, old_keys=None, today=''):
    """The key uses what all members share: the organization, the sheet key, the table index and the title words of every member.
    A new period file with the same title words leaves it unchanged. Two series with the same key take the column names of their
    oldest member in the hash; a third one gets a counter.
    P12a3: with old_keys (the series-keys.csv of an earlier run) a series first takes an old key: the one with the most shared members,
    when the shared members are KEEP_SHARE or more of the old members. An old key goes to one series; on a tie the key with the earlier
    first_seen wins (then the smaller key). A series with no match gets the hash key. Sets s['key'], s['first_seen'] and returns
    {old key: reason} for the old keys that no series took."""
    base = {}
    for s in series:
        ts = [m['t'] for m in s['mem']]
        words = frozenset.intersection(*[title_tokens(pk.get(t['package_id'], {}).get('title', '')) for t in ts])
        s['key0'] = (s['org'], sheet_key(ts[0]['sheet_name'] or ''), ts[0]['table_index'], words)
        base.setdefault(s['key0'], []).append(s)
    used = set()
    taken = {}
    if old_keys:
        owner = collections.defaultdict(list)             # table id -> new series (a table is in one series)
        for i, s in enumerate(series):
            for m in s['mem']:
                owner[m['t']['table_id']].append(i)
        cand = []
        for k, (fs, tids) in old_keys.items():
            shared = collections.Counter(i for tid in tids for i in owner.get(tid, ()))
            for i, n in shared.items():
                if n >= KEEP_SHARE * len(tids):
                    cand.append((-n, fs or '9999', k, i))
        cand.sort()
        for _, _, k, i in cand:
            if k in taken or series[i].get('key'):
                continue
            series[i]['key'] = k
            series[i]['first_seen'] = old_keys[k][0] or today
            taken[k] = i
        used |= set(taken)
    for k, group in base.items():
        for i, s in enumerate(sorted(group, key=lambda s: (s['mem'][0]['period'] or '', s['mem'][0]['t']['table_id']))):
            if s.get('key'):
                continue
            extra = '' if len(group) == 1 else ' '.join(c['name'] for c in colmap[s['mem'][0]['t']['table_id']])
            key = series_key(*k, extra)
            while key in used:
                extra += '+'
                key = series_key(*k, extra)
            used.add(key)
            s['key'], s['first_seen'] = key, today
    lost = {}
    if old_keys:
        owner_of = {m['t']['table_id'] for s in series for m in s['mem']}
        for k, (fs, tids) in old_keys.items():
            if k in taken:
                continue
            if not tids & owner_of:
                lost[k] = 'no member left (not in a series now)'
            elif any(n >= KEEP_SHARE * len(tids) for n in collections.Counter(i for tid in tids for i in owner.get(tid, ())).values()):
                lost[k] = 'matching series took another key'
            else:
                lost[k] = 'members split: no series holds half of them'
    return lost


def materialize(con, parsed, key, live, canon, colmap, has_total, series_dir):
    """Writes the series (without duplicate members) to series/s_<key>.parquet, sorted by period. The columns follow the rules of the
    API view (api.py series_view): canonical names, the widest type, NULL for a missing column."""
    meta = ('period', 'period_source', 'table_id')
    alias = lambda c: c + '_data' if c in meta else c
    q = lambda n: '"%s"' % n.replace('"', '""')
    lit = lambda v: "'%s'" % str(v).replace("'", "''")
    types = {(t['table_id'], c['name']): c['type'] for t in (m['t'] for m in live) for c in colmap[t['table_id']]}
    resolved = {}
    in_live = {m['t']['table_id'] for m in live}
    for cname, g in canon:
        ts = {types[(tid, src[0])] for tid, src in g['src'].items() if tid in in_live and (tid, src[0]) in types}
        resolved[cname] = ts.pop() if len(ts) == 1 else 'DOUBLE' if ts == {'BIGINT', 'DOUBLE'} else 'TIMESTAMP' if ts == {'DATE', 'TIMESTAMP'} else 'VARCHAR'
    any_total = any(has_total[m['t']['table_id']] for m in live)
    parts = []
    for m in live:
        tid = m['t']['table_id']
        sel = ['%s as period' % (lit(m['period']) if m['period'] else 'cast(null as varchar)'), '%s as period_source' % lit(m['source'] or ''),
               '%s as table_id' % lit(tid)]
        for cname, g in canon:
            src = g['src'].get(tid)
            if src is None:
                sel.append('cast(null as %s) as %s' % (resolved[cname], q(alias(cname))))
            elif types[(tid, src[0])] == resolved[cname]:
                sel.append('%s as %s' % (q(src[0]), q(alias(cname))))
            else:
                sel.append('cast(%s as %s) as %s' % (q(src[0]), resolved[cname], q(alias(cname))))
        if any_total:
            sel.append('"_total"' if has_total[tid] else 'false as "_total"')
        sel.append('file_row_number as _rn')
        parts.append("select %s from read_parquet('%s', file_row_number=true)" % (', '.join(sel), os.path.join(parsed, m['t']['parquet_path']).replace("'", "''")))
    os.makedirs(series_dir, exist_ok=True)
    out = os.path.join(series_dir, 's_%s.parquet' % key)
    con.execute("copy (select * exclude (_rn) from (%s) order by period nulls last, table_id, _rn) to '%s' (format parquet, compression zstd)"
                % (' union all by name '.join(parts), out.replace("'", "''")))


# ---------------------------------------------------------------- main run
def run(parsed, catalog, debug=False, keys_from=None):
    t0 = time.time()
    parsed = os.path.abspath(parsed)
    cat = duckdb.connect(os.path.join(parsed, 'catalog.duckdb'), read_only=True)
    pk, rs = load_datasets(catalog)
    tabs, colmap = load_tables(cat)
    log.info('%d tables', len(tabs))
    pq = duckdb.connect(':memory:')
    kinds, tiers, reasons, lang, cells, has_total = {}, {}, {}, {}, {}, {}
    cache = load_cache(parsed)
    hits = 0
    for k, t in enumerate(tabs):
        tid = t['table_id']
        cols = colmap[tid]
        ck = cache_key(t)
        e = cache.get(ck)
        if e is None:
            ht, rows = sample(pq, os.path.join(parsed, t['parquet_path']))
            strs = [str(v)[:200] for r in rows[:25] for v in r if isinstance(v, str)]
            e = cache[ck] = {'has_total': ht, 'f': analyse(cols, rows, ht),
                             'lang': guess_language([c['source_text'] or c['name'] for c in cols], strs),
                             'cells': sorted({x.strip() for x in strs if len(x) <= 12})}
        else:
            hits += 1
        f = e['f']
        has_total[tid], lang[tid], cells[tid] = e['has_total'], e['lang'], set(e['cells'])
        kind, kr = classify_kind(t, f)
        tier, tr = classify_tier(t, kind, f)
        kinds[tid], tiers[tid], reasons[tid] = kind, tier, kr + tr
        if debug and k % 2000 == 0:
            log.debug('%d tables classified', k)
    log.info('classified in %.1f s (%d of %d from the cache)', time.time() - t0, hits, len(tabs))
    trans = link_translations(tabs, lang, cells)

    # series
    elig = [t for t in tabs if tiers[t['table_id']] in ('A', 'B') and kinds[t['table_id']] == 'data' and t['table_id'] not in trans
            and sum(1 for c in colmap[t['table_id']] if GENERIC_NAME.match(c['name'])) < 0.5 * len(colmap[t['table_id']])
            and sum(1 for c in colmap[t['table_id']] if not is_aux(c['name'])) >= 2]
    groups, joins, toks = build_series(elig, colmap, None, rs, pk)
    log.info('%d candidate series from %d tables (%.1f s)', len(groups), len(elig), time.time() - t0)
    series = []
    for g in groups:
        org = g[0]['organization'] or ''
        mem = []
        per_res = collections.Counter(t['resource_id'] for t in g)
        for t in g:
            r = rs.get(t['resource_id'], {})
            d = pk.get(t['package_id'], {})
            srcs = [('resource_name', r.get('name')), ('dataset_title', d.get('title')), ('sheet_name', t['sheet_name']), ('file_name', r.get('file'))]
            if per_res[t['resource_id']] > 1:        # several sheets of one file: the sheet name tells them apart
                srcs.insert(0, srcs.pop(2))
            period, src = extract_period(srcs, r.get('created'))
            mem.append({'t': t, 'period': period, 'source': src, 'issues': [], 'total': has_total[t['table_id']]})
        mem.sort(key=lambda m: (m['period'] or '', m['t']['table_id']))
        for m in mem:                                  # P12a2: hash of the data rows (cached)
            ck = cache_key(m['t'])
            if 'hash' not in cache[ck]:
                cache[ck]['hash'] = content_hash(pq, os.path.join(parsed, m['t']['parquet_path']), has_total[m['t']['table_id']])
            m['hash'] = cache[ck]['hash']
            m['dup_of'] = None
        mark_duplicates(mem, rs)
        series.append({'org': org, 'mem': mem, 'key': None})
    lost = assign_keys(series, pk, colmap, load_old_keys(keys_from) if keys_from else None, time.strftime('%Y-%m-%d'))
    with open(os.path.join(parsed, 'series-keys.csv'), 'w', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['series_id', 'table_id', 'first_seen'])
        for s in sorted(series, key=lambda s: s['key']):
            w.writerows([s['key'], m['t']['table_id'], s['first_seen']] for m in s['mem'])
    series.sort(key=lambda s: (s['org'], title_for(s, pk), s['key']))
    save_cache(parsed, cache)

    out_path = os.path.join(parsed, 'enrich.duckdb')
    if os.path.exists(out_path):
        os.remove(out_path)
    en = duckdb.connect(out_path)
    en.execute('create table table_class(table_id varchar primary key, kind varchar, tier varchar, reasons varchar[], translation_of varchar, language varchar)')
    en.execute('create table series(series_id varchar primary key, organization varchar, org_title varchar, title varchar, signature varchar, '
               'column_names varchar[], members integer, first_period varchar, last_period varchar, view varchar, weak_members integer, '
               'dup_periods integer, cols_added integer, cols_removed integer, cols_renamed integer, drift_examples varchar[], '
               'dup_content integer, repeated integer, materialized boolean)')
    en.execute('create table series_members(series_id varchar, table_id varchar, period varchar, period_source varchar, issues varchar[], has_total boolean, '
               'duplicate_of varchar, content_hash varchar)')
    en.execute('create table series_columns(series_id varchar, canonical varchar, table_id varchar, source_name varchar, score double)')
    en.executemany('insert into table_class values (?,?,?,?,?,?)',
                   [[t['table_id'], kinds[t['table_id']], tiers[t['table_id']], reasons[t['table_id']], trans.get(t['table_id']), lang[t['table_id']]] for t in tabs])
    stats = {'series': 0, 'members': 0, 'weak': 0, 'dup': 0, 'dup_content': 0, 'repeated': 0, 'materialized': 0}
    review = []
    sm_rows, sc_rows, s_rows = [], [], []
    series_dir = os.path.join(parsed, 'series')
    mat_sig = cache.setdefault('_series_files', {})       # key -> signature of the members and columns that the file was written from
    keep_files = set()
    t_mat = 0.0
    skipped = 0
    for s in series:
        n = s['key']
        mem = s['mem']
        members = [m['t'] for m in mem]
        canon = canonical_columns(members, colmap, toks)
        for cname, g in canon:
            for t in members:
                src = g['src'].get(t['table_id'])
                sc_rows.append([n, cname, t['table_id'], src[0] if src else None, src[1] if src else None])
        first, last = members[0]['table_id'], members[-1]['table_id']
        have_first = {i for i, (c, g) in enumerate(canon) if first in g['src']}
        have_last = {i for i, (c, g) in enumerate(canon) if last in g['src']}
        added = [canon[i][0] for i in sorted(have_last - have_first)]
        removed = [canon[i][0] for i in sorted(have_first - have_last)]
        renamed = []
        for cname, g in canon:
            names = []
            for t in members:
                x = g['src'].get(t['table_id'])
                if x and (not names or names[-1] != x[0]):
                    names.append(x[0])
            if len(set(names)) > 1:
                renamed.append('%s -> %s' % (names[0], next(n for n in names if n != names[0])))
        ex = (['added: ' + x for x in added[:2]] + ['removed: ' + x for x in removed[:2]] + ['renamed: ' + x for x in renamed[:3]])[:5]
        periods = [m['period'] for m in mem if m['period']]
        weak = sum(1 for m in mem if m['source'] == 'created')
        dup = sum(1 for m in mem if 'duplicate_period' in m['issues'])
        dupc = sum(1 for m in mem if m['dup_of'])
        rep_c = sum(1 for m in mem if 'repeated_content' in m['issues'])
        live = [m for m in mem if not m['dup_of']]
        mat = len(live) >= MAT_MIN
        if mat:
            t1 = time.time()
            sig = hashlib.sha1(json.dumps([[cache_key(m['t']), m['period'], m['source']] for m in live] + [[c, sorted((k, v[0]) for k, v in g['src'].items())] for c, g in canon]).encode()).hexdigest()
            fname = os.path.join(series_dir, 's_%s.parquet' % n)
            keep_files.add(fname)
            if mat_sig.get(n) == sig and os.path.isfile(fname):
                skipped += 1                                   # same members, same columns: the file is still right
            else:
                materialize(pq, parsed, n, live, canon, colmap, has_total, series_dir)
                mat_sig[n] = sig
            t_mat += time.time() - t1
            stats['materialized'] += 1
        d0 = pk.get(members[-1]['package_id'], {})
        sig = ' | '.join(c for c, _ in canon[:12])
        s_rows.append([n, s['org'], d0.get('org_title'), title_for(s, pk), sig, [c for c, _ in canon], len(mem), min(periods) if periods else None,
                       max(periods) if periods else None, 's_%s' % n, weak, dup, len(added), len(removed), len(renamed), ex,
                       dupc, rep_c, mat])
        for m in mem:
            sm_rows.append([n, m['t']['table_id'], m['period'], m['source'], m['issues'], m['total'], m['dup_of'], m['hash']])
        stats['series'] += 1
        stats['members'] += len(mem)
        stats['weak'] += weak
        stats['dup'] += dup
        stats['dup_content'] += dupc
        stats['repeated'] += rep_c
        stats['repeated_any'] = stats.get('repeated_any', 0) + sum(1 for m in mem if m.get('rep_any'))
        # weak joins for review: pairs of consecutive different signatures
        tids = {m['t']['table_id'] for m in mem}
        for (a, b), (sc, nm) in joins.items():
            if a in tids and sc < REVIEW_BELOW:
                review.append([n, s_rows[-1][3], s['org'], round(sc, 3), nm, a, b,
                               ' | '.join(c for c, _ in toks[a]), ' | '.join(c for c, _ in toks[b])])
    if os.path.isdir(series_dir):                          # files of series that no longer qualify
        for fn in os.listdir(series_dir):
            if os.path.join(series_dir, fn) not in keep_files:
                os.remove(os.path.join(series_dir, fn))
    save_cache(parsed, cache)
    for table, width, data in (('series', 19, s_rows), ('series_members', 8, sm_rows), ('series_columns', 5, sc_rows)):
        if data:
            en.executemany('insert into %s values (%s)' % (table, ','.join('?' * width)), data)
    en.close()

    # review-kinds.csv
    names = {t['table_id']: t for t in tabs}
    with open(os.path.join(parsed, 'review-kinds.csv'), 'w', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['table_id', 'tier', 'kind', 'confidence', 'rows', 'columns', 'language', 'organization', 'dataset', 'sheet', 'reasons'])
        for t in tabs:
            tid = t['table_id']
            if tiers[tid] in ('B', 'C'):
                w.writerow([tid, tiers[tid], kinds[tid], t['confidence'], t['data_rows'], t['columns'], lang[tid], t['organization'],
                            pk.get(t['package_id'], {}).get('title', ''), t['sheet_name'], '; '.join(reasons[tid])])
    with open(os.path.join(parsed, 'review-series.csv'), 'w', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['series_id', 'title', 'organization', 'score', 'matched', 'table_a', 'table_b', 'columns_a', 'columns_b'])
        w.writerows(review)
    if keys_from:
        stats['keys_old'] = len(load_old_keys(keys_from))
        stats['keys_kept'] = stats['keys_old'] - len(lost)
        stats['keys_lost'] = dict(collections.Counter(lost.values()))
        log.info('keys lost: %s', json.dumps(lost))
    cnt_kind = collections.Counter(kinds.values())
    cnt_tier = collections.Counter(tiers.values())
    stats.update(materialize_seconds=round(t_mat, 1), materialize_skipped=skipped, cache_hits=hits, tables=len(tabs), kinds=dict(cnt_kind), tiers=dict(cnt_tier), translations=len(trans), review_rows=len(review),
                 seconds=round(time.time() - t0, 1))
    return stats


def title_for(s, pk):
    """The series title: the most frequent dataset title without period words; the newest member breaks a tie."""
    cnt = collections.Counter()
    last = {}
    for k, m in enumerate(s['mem']):
        tt = strip_period(pk.get(m['t']['package_id'], {}).get('title', ''))
        cnt[tt] += 1
        last[tt] = k
    return max(cnt, key=lambda x: (cnt[x], last[x])) if cnt else ''


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--parsed', required=True)
    ap.add_argument('--catalog', required=True)
    ap.add_argument('--keys-from', help='series-keys.csv of an earlier run: a series with half or more of the members of an old key takes that key')
    ap.add_argument('--debug', action='store_true')
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.debug else logging.INFO, format='%(asctime)s %(message)s')
    print(json.dumps(run(a.parsed, a.catalog, a.debug, a.keys_from), indent=1))


if __name__ == '__main__':
    main()
