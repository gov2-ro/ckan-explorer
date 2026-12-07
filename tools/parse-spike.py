"""P10a parse spike: measure how many data.gov.ro files a simple parser turns into clean tables.

Usage (parse and report need the venv with python-calamine and duckdb; run them with -I):
  python3 tools/parse-spike.py sample
  python3 tools/parse-spike.py download
  venv/bin/python -I tools/parse-spike.py parse
  venv/bin/python -I tools/parse-spike.py report

Files: data/data.gov.ro/spike-p10a/ (sample.csv, download.jsonl, report.jsonl, labels.csv, summary.json).
Downloads: /Volumes/DCx2/gov2/data.gov.ro-p10a-spike/files/<resource_id>/file
The script never runs code from a downloaded file. Run it from outside the files folder.
"""
import csv, json, os, random, re, sys, time, collections, statistics, zipfile
from datetime import datetime, date

ROOT = '/Users/pax/devbox/gov2/scrapers1/ckan-explorer'
OUT = os.path.join(ROOT, 'data/data.gov.ro/spike-p10a')
FILES = '/Volumes/DCx2/gov2/data.gov.ro-p10a-spike/files'
ANPM = 'agentia-nationala-pentru-protectia-mediului'
MAXB = 10 * 1024 * 1024
TARGET = {'XLSX': 100, 'XLS': 90, 'CSV': 80, 'ODS': 30}


def fmt_of(r):
    return (r.get('format') or '').upper().lstrip('.')


def load_resources():
    for l in open(os.path.join(ROOT, 'data/data.gov.ro/datasets.jsonl')):
        p = json.loads(l)
        org = (p.get('organization') or {}).get('name', '')
        for r in p['resources']:
            yield p, org, r


def size_of(r):
    try:
        return int(r.get('size'))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- sample
def cmd_sample():
    rnd = random.Random(42)
    os.makedirs(OUT, exist_ok=True)
    cands = collections.defaultdict(list)
    anpm = []
    for p, org, r in load_resources():
        f = fmt_of(r)
        s = size_of(r)
        row = dict(resource_id=r['id'], dataset=p['name'], org=org, format=f, size=s if s is not None else '',
                   created=(r.get('created') or '')[:10], datastore=bool(r.get('datastore_active')),
                   name=r.get('name') or '', url=r.get('url') or '')
        if f in TARGET and (s is None or s < MAXB):
            cands[f].append(row)
        elif f == 'XML' and org == ANPM:
            anpm.append(row)
    rows = []
    for f, n in TARGET.items():
        pool = cands[f]
        rnd.shuffle(pool)
        want_ds = n // 2
        chosen, orgc = [], collections.Counter()
        for flag in (True, False):
            quota = want_ds if flag else n - len(chosen)  # a shortfall of datastore files moves to the rest
            sub = [x for x in pool if x['datastore'] == flag]
            years = collections.defaultdict(list)
            for x in sub:
                years[x['created'][:4]].append(x)
            ys = sorted(years)
            got = 0
            while got < quota and any(years[y] for y in ys):
                for y in ys:
                    while years[y]:
                        x = years[y].pop()
                        if orgc[x['org']] < (15 if f == 'ODS' else 10):  # ODS: only 7 orgs publish it; cap 15
                            orgc[x['org']] += 1
                            chosen.append(x)
                            got += 1
                            break
                    if got >= quota:
                        break
            if got < quota:
                print('short', f, flag, got, quota)
        rows += chosen
    rnd.shuffle(anpm)
    mon = ['IANUARIE', 'FEBRUARIE', 'MARTIE', 'APRILIE', 'MAI', 'IUNIE', 'IULIE', 'AUGUST', 'SEPTEMBRIE', 'OCTOMBRIE', 'NOIEMBRIE', 'DECEMBRIE']
    seen_ds, seen_ym, picked = set(), set(), []
    for x in anpm:
        m = [i for i, k in enumerate(mon) if k in x['name'].upper()]
        y = re.search(r'(20\d\d)', x['name'])
        ym = (y.group(1) if y else '', m[0] if m else -1)
        if x['dataset'] in seen_ds or ym in seen_ym:
            continue
        seen_ds.add(x['dataset']); seen_ym.add(ym); picked.append(x)
        if len(picked) == 20:
            break
    rows += picked
    with open(os.path.join(OUT, 'sample.csv'), 'w', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)
    c = collections.Counter((x['format'], x['datastore']) for x in rows)
    print(len(rows), sorted(c.items()))


# ---------------------------------------------------------------- download
def cmd_download():
    import urllib.request, urllib.error
    if not os.path.ismount('/Volumes/DCx2'):
        sys.exit('DCx2 is not mounted')
    rows = list(csv.DictReader(open(os.path.join(OUT, 'sample.csv'))))
    logp = os.path.join(OUT, 'download.jsonl')
    done = set()
    if os.path.exists(logp):
        done = {json.loads(l)['resource_id'] for l in open(logp)}
    lg = open(logp, 'a')
    nreq = 0
    for i, x in enumerate(rows, 1):
        if x['resource_id'] in done:
            continue
        d = os.path.join(FILES, x['resource_id'])
        os.makedirs(d, exist_ok=True)
        rec = dict(resource_id=x['resource_id'], status=None, bytes=0, content_type=None, magic=None, error=None, truncated=False)
        t0 = time.time()
        try:
            req = urllib.request.Request(x['url'].replace('http://', 'https://', 1), headers={'User-Agent': 'Mozilla/5.0'})
            nreq += 1
            with urllib.request.urlopen(req, timeout=60) as resp:
                rec['status'] = resp.status
                rec['content_type'] = resp.headers.get('Content-Type')
                data = resp.read(MAXB + 1)
            if len(data) > MAXB:
                rec['truncated'] = True
                data = data[:MAXB]
            rec['bytes'] = len(data)
            rec['magic'] = data[:8].hex()
            if not rec['truncated']:
                open(os.path.join(d, 'file'), 'wb').write(data)
        except urllib.error.HTTPError as e:
            rec['status'] = e.code; rec['error'] = str(e)
        except Exception as e:
            rec['error'] = repr(e)[:200]
        rec['secs'] = round(time.time() - t0, 2)
        lg.write(json.dumps(rec) + '\n'); lg.flush()
        print(i, len(rows), rec['status'], rec['bytes'], rec['error'] or '', flush=True)
        time.sleep(0.5)
    print('requests sent this run:', nreq)


# ---------------------------------------------------------------- parse helpers
def empty(v):
    return v is None or (isinstance(v, str) and not v.strip())


def kind(v):
    if empty(v):
        return 'e'
    if isinstance(v, bool):
        return 'b'
    if isinstance(v, (int, float)):
        return 'n'
    if isinstance(v, (datetime, date)):
        return 'd'
    s = str(v).strip()
    if re.fullmatch(r'[-+]?\d+([.,]\d+)?%?', s):
        return 'n'
    return 's'


def sniff(path):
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
        return 'zip-other'
    if b[:4] == bytes.fromhex('d0cf11e0'):
        return 'xls'
    if b[:4] == b'%PDF':
        return 'pdf'
    s = b.lstrip(b'\xef\xbb\xbf \r\n\t').lower()
    if s.startswith(b'<?xml'):
        return 'xml'
    if s.startswith(b'<!doc') or s.startswith(b'<html'):
        return 'html'
    return 'text'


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
    """Header rule: in the first 30 rows of the block, the first row that
    (1) has at least 40% of the modal width W filled (W = most common non-empty count of rows with 2+ cells),
    (2) has at least 80% string cells (not numbers, not dates), (3) has at least 90% distinct values,
    (4) is followed, within the next 3 non-blank rows, by a row with at least 50% of W filled.
    Rule v1 used 70% in (1) and only the next row in (4): 60% right on 40 labels.
    Returns (row index or None, W)."""
    cnt = collections.Counter(nonempty(rows[i]) for i in range(a, b) if nonempty(rows[i]) >= 2)
    if not cnt:
        return None, 0
    W = max(cnt.items(), key=lambda kv: (kv[1], kv[0]))[0]
    for i in range(a, min(b - 1, a + 30)):
        r = rows[i]
        vals = [v for v in r if not empty(v)]
        if len(vals) < 2 or len(vals) < 0.4 * W:
            continue
        ks = [kind(v) for v in vals]
        if ks.count('s') < 0.8 * len(vals):
            continue
        sv = [str(v).strip().lower() for v in vals]
        if len(set(sv)) < 0.9 * len(sv):
            continue
        # data must follow: one of the next 3 non-blank rows has at least 50% of W filled
        nxt = [rows[j] for j in range(i + 1, b) if nonempty(rows[j])][:3]
        if not any(nonempty(r_) >= 0.5 * W for r_ in nxt):
            continue
        return i, W
    return None, W


def analyse_block(rows, a, b):
    """One table from rows[a:b]. Returns a dict with header row and issues."""
    h, W = find_header(rows, a, b)
    issues = []
    if h is None:
        if b - a < 3 or W < 2:
            return dict(start=a, end=b, header_row=None, ncols=W, nrows=b - a, header=[], issues=['no_table_or_header'], good=False)
        issues.append('no_header')
        h = a - 1
        data_start = a
    else:
        data_start = h + 1
        if h > a:
            issues.append('title_rows')
        hdr = rows[h]
        nxt = rows[h + 1] if h + 1 < b else []
        nk = [kind(v) for v in nxt if not empty(v)]
        if nk and nk.count('s') == len(nk) and h + 2 < b:
            below = [kind(v) for v in rows[h + 2] if not empty(v)]
            if below and below.count('n') >= 0.5 * len(below):
                issues.append('multi_row_header')
                data_start = h + 2
        hv = trim(hdr)
        if nonempty(hv) < len(hv) * 0.85 and nonempty(hv) >= 2:
            issues.append('merged_header')
    end = b
    notes = 0
    while end - 1 > data_start and W >= 3 and nonempty(rows[end - 1]) == 1:
        end -= 1; notes += 1
    if notes:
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
    empty_cols = 0
    for c in range(width):
        if all(empty(r[c]) if c < len(r) else True for r in rows[data_start:end]):
            empty_cols += 1
    if empty_cols:
        issues.append('empty_columns')
    if any(v is None for v in hdr_cells) and 'no_header' not in issues:
        issues.append('blank_header_cells')
    nrows = end - data_start
    good = nrows >= 2 and width >= 2 and 'no_header' not in issues
    return dict(start=a, end=end, header_row=h if h >= a else None, data_start=data_start, ncols=width, nrows=nrows,
                header=hdr_cells, issues=issues, empty_cols=empty_cols, good=good)


def merge_blocks(rows, blocks):
    """A block of 1-3 rows that look like a header (2+ cells, mostly text), followed within 5 blank rows
    by another block, joins that block. Header rows often sit above a gap of blank rows."""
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


def tables_of(rows):
    out = [analyse_block(rows, a, b) for (a, b) in merge_blocks(rows, split_blocks(rows))]
    gi = [i for i, t in enumerate(out) if t['good']]
    for i, t in enumerate(out):
        if not t['good'] and gi:
            if i < gi[0]:
                out[gi[0]]['issues'].append('title_rows')
            elif i > gi[-1] and t['nrows'] <= 5:
                out[gi[-1]]['issues'].append('notes_below')
    for t in out:
        t['issues'] = sorted(set(t['issues']))
    return out


def csv_rows(path, rep):
    import duckdb
    raw = open(path, 'rb').read()
    try:
        if raw[:2] in (b'\xff\xfe', b'\xfe\xff'):
            txt = raw.decode('utf-16'); enc = 'utf-16'
        else:
            txt = raw.decode('utf-8-sig'); enc = 'utf-8'
    except UnicodeDecodeError:
        txt = raw.decode('cp1250', errors='replace'); enc = 'cp1250'
    rep['encoding'] = enc
    tmp = os.path.join(os.environ.get('P10A_TMP', '/tmp'), 'csvtmp.csv')
    open(tmp, 'w', encoding='utf-8', newline='').write(txt)
    con = duckdb.connect()
    delim = None
    try:
        delim = con.execute("select Delimiter from sniff_csv(?)", [tmp]).fetchall()[0][0]
    except Exception as e:
        rep['sniff_error'] = str(e)[:100]
    rep['delimiter'] = delim
    kw = dict(header=False, all_varchar=True, null_padding=True, ignore_errors=True, parallel=False)
    if delim:
        kw['delimiter'] = delim
    return [list(r) for r in con.read_csv(tmp, **kw).fetchall()]


def parse_one(rid, declared, path):
    rep = dict(resource_id=rid, declared=declared, real=None, ok=False, error=None, sheets=[])
    t0 = time.time()
    try:
        real = sniff(path)
        rep['real'] = real
        if real in ('xlsx', 'xls', 'ods'):
            from python_calamine import CalamineWorkbook
            wb = CalamineWorkbook.from_path(path)
            for si, name in enumerate(wb.sheet_names):
                sh = wb.get_sheet_by_index(si)
                rows = sh.to_python(skip_empty_area=False)
                try:
                    merged = len(sh.merged_cell_ranges or [])
                except Exception:
                    merged = None
                ts = tables_of(rows)
                if merged:
                    for t in ts:
                        if t['good']:
                            t['issues'] = sorted(set(t['issues']) | {'merged_cells'})
                rep['sheets'].append(dict(name=name, nrows=len(rows), merged=merged, tables=ts))
            rep['ok'] = True
        elif real == 'text':
            rows = csv_rows(path, rep)
            rep['sheets'].append(dict(name='csv', nrows=len(rows), merged=0, tables=tables_of(rows)))
            rep['ok'] = True
        elif real == 'xml':
            rep.update(parse_anpm(path))
        else:
            rep['error'] = 'unsupported real format ' + real
    except Exception as e:
        rep['error'] = repr(e)[:300]
    rep['secs'] = round(time.time() - t0, 3)
    return rep


def _depth(e, d=0):
    return max([_depth(c, d + 1) for c in e] + [d])


def parse_anpm(path):
    """Adapter for the ANPM air-quality XML. Makes the long table
    (station_code, station_description, parameter_name, formula, date, value, validated, certified, version)
    and keeps its size, the schema variant and the count of readings."""
    import xml.etree.ElementTree as ET
    root = ET.parse(path).getroot()
    ln = lambda t: t.rsplit('}', 1)[-1]
    ns = root.tag[1:].split('}')[0] if root.tag.startswith('{') else ''
    rows, variants, params, bad = [], set(), 0, 0
    for st in root:
        if ln(st.tag) != 'station':
            variants.add('other:' + ln(st.tag)); continue
        for p in st:
            if ln(p.tag) != 'parameter':
                continue
            params += 1
            for m in p:
                variants.add(ln(m.tag) + '(' + ','.join(sorted(m.attrib)) + ')')
                v = m.get('value')
                try:
                    float(v)
                except (TypeError, ValueError):
                    bad += 1
                rows.append((st.get('code'), st.get('description'), p.get('name'), p.get('formula'), m.get('date'), v,
                             m.get('validated'), m.get('certified'), m.get('version')))
    return dict(ok=True, anpm=dict(ns=ns, root=ln(root.tag), stations=sum(1 for _ in root), parameters=params,
                                   readings=len(rows), bad_values=bad, variants=sorted(variants)))


def cmd_parse():
    os.environ.setdefault('P10A_TMP', '/private/tmp/claude-501/s/093901662856/scratchpad')
    rows = list(csv.DictReader(open(os.path.join(OUT, 'sample.csv'))))
    dl = {json.loads(l)['resource_id']: json.loads(l) for l in open(os.path.join(OUT, 'download.jsonl'))}
    with open(os.path.join(OUT, 'report.jsonl'), 'w') as fh:
        for x in rows:
            path = os.path.join(FILES, x['resource_id'], 'file')
            if x['resource_id'] not in dl or not os.path.exists(path):
                continue
            rep = parse_one(x['resource_id'], x['format'], path)
            fh.write(json.dumps(rep, ensure_ascii=False, default=str) + '\n')
    print('parsed')


# ---------------------------------------------------------------- report
def norm_name(v):
    v = re.sub(r'\s+', ' ', str(v or '')).strip().lower()
    return re.sub(r'\.0$', '', v)


def cmd_report():
    S = {r['resource_id']: r for r in csv.DictReader(open(os.path.join(OUT, 'sample.csv')))}
    DL = {json.loads(l)['resource_id']: json.loads(l) for l in open(os.path.join(OUT, 'download.jsonl'))}
    R = {}
    for l in open(os.path.join(OUT, 'report.jsonl')):
        r = json.loads(l); R[r['resource_id']] = r
    FLD = {}
    for l in open(os.path.join(ROOT, 'data/data.gov.ro/fields.jsonl')):
        r = json.loads(l)
        if r.get('status') == 'ok':
            FLD[r['resource_id']] = [norm_name(f['id']) for f in r['fields'] if f['id'] != '_id']
    # population: all resources, and wave 1
    pop, wave = collections.Counter(), collections.Counter()
    new_ds = set()
    allres = []
    for pk, org, r in load_resources():
        allres.append((pk, org, r))
        if (r.get('created') or '') >= '2023-01-01':
            new_ds.add(pk['name'])
    for pk, org, r in allres:
        f = fmt_of(r); sz = size_of(r)
        key = 'ANPM_XML' if (f == 'XML' and org == ANPM) else f
        pop[key] += 1
        if f in TARGET and (sz is None or sz <= MAXB) and pk['name'] in new_ds:
            wave[f] += 1
    total_res = len(allres)
    S_out = {}
    fm = collections.defaultdict(lambda: collections.defaultdict(float))
    def good_file(r):
        return any(t['good'] for sh in r['sheets'] for t in sh['tables'])
    def first_good(r, si=0):
        if si >= len(r['sheets']):
            return None
        return next((t for t in r['sheets'][si]['tables'] if t['good']), None)
    stat = {}
    for f in list(TARGET) + ['XML']:
        ids = [i for i, x in S.items() if x['format'] == f]
        d = [DL[i] for i in ids if i in DL]
        okdl = [i for i in ids if DL[i]['status'] == 200 and not DL[i]['truncated']]
        reps = [R[i] for i in okdl if i in R]
        parsed = [r for r in reps if r['ok']]
        sheets = [len(r['sheets']) for r in parsed if f != 'XML']
        tps = [len(sh['tables']) for r in parsed for sh in r['sheets']]
        gf = [r for r in parsed if (good_file(r) if f != 'XML' else r['anpm']['readings'] > 0)]
        stat[f] = dict(sampled=len(ids), http_ok=len(okdl), truncated_over_10MB=sum(DL[i]['truncated'] for i in ids),
                       failed_download=sum(1 for i in ids if DL[i]['status'] != 200),
                       real_differs=sum(1 for r in reps if r['real'] != f.lower() and not (f == 'CSV' and r['real'] == 'text')),
                       parsed_no_error=len(parsed), errors=len(reps) - len(parsed),
                       sheets_per_file_mean=round(statistics.mean(sheets), 2) if sheets else None,
                       sheets_max=max(sheets) if sheets else None,
                       tables_per_sheet_mean=round(statistics.mean(tps), 2) if tps else None,
                       files_with_good_table=len(gf),
                       real_formats=dict(collections.Counter(r['real'] for r in reps)))
    # header accuracy against labels
    lab = list(csv.DictReader(open(os.path.join(OUT, 'labels.csv'))))
    strict = lenient = n = 0
    dp_n = dp_right = 0
    wrong = []
    for x in lab:
        r = R.get(x['resource_id'])
        if not r or not r['ok']:
            continue
        n += 1
        want = int(x['header_row'])
        sh = r['sheets'][int(x['sheet'])]['tables'] if r['sheets'] else []
        ft = next((t for t in sh if t['good']), None) or next((t for t in sh if t['header_row'] is not None), None) or (sh[0] if sh else None)
        got = ft['header_row'] if ft and ft['header_row'] is not None else -1
        if ft and 'no_header' in ft['issues']:
            got = -1
        ok = got == want
        strict += ok
        lenient += ok or any(t['good'] and t['header_row'] == want for t in sh)
        if not ok:
            wrong.append((x['resource_id'][:8], want, got))
        if x['resource_id'] in FLD and want >= 0:
            t = next((t for t in sh if t['header_row'] == want), None)
            if t:
                dp_n += 1
                dp_right += set(FLD[x['resource_id']]) == {norm_name(v) for v in t['header'] if v}
    # hold-out: 12 labels written after the rule was tuned (labels-holdout.csv: resource_id, header_row)
    hold = {}
    hp = os.path.join(OUT, 'labels-holdout.csv')
    if os.path.exists(hp):
        hn = hr = 0
        for x in csv.DictReader(open(hp)):
            r = R[x['resource_id']]; sh = r['sheets'][0]['tables']
            ft = next((t for t in sh if t['good']), None) or next((t for t in sh if t['header_row'] is not None), None)
            hn += 1; hr += (ft['header_row'] if ft else -1) == int(x['header_row'])
        hold = dict(n=hn, right=hr)
    # agreement with DataPusher over the sample
    agree = agree_j = dpn = 0
    dp_row0 = {True: collections.Counter(), False: collections.Counter()}
    diffs = []
    for i, r in R.items():
        if i in FLD and r['ok'] and S[i]['format'] != 'XML':
            t = first_good(r)
            if not t:
                continue
            dpn += 1
            a = [norm_name(v) for v in t['header'] if v]; b = [v for v in FLD[i]]
            agree += a == b
            dp_row0[t['header_row'] == 0][a == b] += 1
            ja = len(set(a) & set(b)) / max(1, len(set(a) | set(b)))
            agree_j += ja >= 0.8
            if ja < 0.8: diffs.append(i)
    # issues
    ic = collections.Counter(); iex = {}
    for i, r in R.items():
        if S[i]['format'] == 'XML' or not r['ok']:
            continue
        seen = set()
        for sh in r['sheets']:
            for t in sh['tables']:
                if t['good']:
                    seen |= set(t['issues'])
        for k in seen:
            ic[k] += 1; iex.setdefault(k, i)
    lab_ic = collections.Counter(k for x in lab for k in x['issues'].split(';') if k)
    enc = collections.Counter((r.get('encoding'), r.get('delimiter')) for r in R.values() if S[r['resource_id']]['format'] == 'CSV' and r['ok'])
    secs = [r['secs'] for r in R.values() if S[r['resource_id']]['format'] != 'XML']
    # why a file has no good table
    nogood = collections.Counter()
    for i, r in R.items():
        if S[i]['format'] == 'XML' or not r['ok'] or good_file(r): continue
        nogood['all_sheets_empty' if all(sh['nrows'] == 0 for sh in r['sheets']) else 'no_table_with_header_and_2_rows'] += 1
    # anpm
    anpm = [r['anpm'] for r in R.values() if 'anpm' in r]
    rd = [a['readings'] for a in anpm]
    anpm_sum = dict(files=len(anpm), no_readings=sum(1 for v in rd if v == 0), readings_min_nonzero=min([v for v in rd if v], default=0),
                    readings_median_nonzero=statistics.median([v for v in rd if v] or [0]), readings_max=max(rd), total_readings=sum(rd),
                    variants=dict(collections.Counter(json.dumps(a['variants']) for a in anpm)), namespaces=dict(collections.Counter(a['ns'] for a in anpm)),
                    bad_values=sum(a['bad_values'] for a in anpm))
    anpm_share = 1 - anpm_sum['no_readings'] / max(1, len(anpm))
    # forecast
    def rate(f, subset=None):
        ids = [i for i, x in S.items() if x['format'] == f and i in DL and DL[i]['status'] == 200 and not DL[i]['truncated']
               and (subset is None or subset(x))]
        g = sum(1 for i in ids if i in R and R[i]['ok'] and good_file(R[i]))
        return g, len(ids)
    hdr_acc = strict / n if n else 0
    fc = {}
    tab_total = 0
    for f in TARGET:
        g, m = rate(f)
        fc[f] = dict(population=pop[f], sample_ok=m, good=g, rate=round(g / m, 3), expected=round(pop[f] * g / m))
        tab_total += fc[f]['expected']
    anpm_exp = round(pop['ANPM_XML'] * anpm_share)
    fc_all = dict(per_format=fc, tabular_expected=tab_total, anpm_expected=anpm_exp, total_resources=total_res,
                  share_tabular_only=round(tab_total / total_res, 3), share_with_anpm=round((tab_total + anpm_exp) / total_res, 3),
                  share_with_anpm_and_header_accuracy=round((tab_total * hdr_acc + anpm_exp) / total_res, 3),
                  assumption='other XML (1,731), TXT, JSON, PDF and others count as 0; files over 10 MB take the rate of their format')
    # wave 1
    sub = lambda x: x['dataset'] in new_ds
    fw = {}; wt = 0; wn = 0
    for f in TARGET:
        g, m = rate(f, sub)
        ge, me = rate(f)
        r_ = g / m if m else ge / me
        fw[f] = dict(population=wave[f], sample_in_wave1=m, good=g, rate=round(r_, 3), expected=round(wave[f] * r_))
        wt += fw[f]['expected']; wn += m
    wp = sum(wave.values())
    fc_w = dict(per_format=fw, wave1_files=wp, sample_files_in_wave1=wn, expected_good=wt, share=round(wt / wp, 3),
                share_with_header_accuracy=round(wt * hdr_acc / wp, 3))
    out = dict(by_format=stat,
               header=dict(holdout=hold, labels=n, strict_right=strict, strict_share=round(strict / n, 3), lenient_right=lenient,
                           lenient_share=round(lenient / n, 3), wrong_strict=wrong,
                           datapusher_vs_label=dict(n=dp_n, datapusher_right=dp_right),
                           datapusher_agreement=dict(n=dpn, header_row0_equal=dict(dp_row0[True]), header_below_row0_equal=dict(dp_row0[False]), exact=agree, jaccard_ge_0_8=agree_j, differing=diffs[:10])),
               issues_detected_files=dict(ic), issue_examples=iex, issues_labelled_files=dict(lab_ic),
               no_good_table_reasons=dict(nogood),
               csv_encoding_delimiter={f'{k[0]}|{k[1]}': v for k, v in enc.items()},
               parse_secs=dict(median=statistics.median(secs), max=max(secs), n=len(secs)),
               anpm=anpm_sum, forecast_all=fc_all, forecast_wave1=fc_w,
               downloads=dict(requests=len(DL), bytes=sum(d['bytes'] for d in DL.values()),
                              status=dict(collections.Counter(str(d['status']) for d in DL.values()))))
    json.dump(out, open(os.path.join(OUT, 'summary.json'), 'w'), indent=1, ensure_ascii=False)
    print(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == '__main__':
    globals()['cmd_' + sys.argv[1]]()
