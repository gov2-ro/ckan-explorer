"""Compute the data-quality numbers of a CKAN portal (data.gov.ro) as one JSON file.

Usage:
  python tools/quality-report.py --catalog data/data.gov.ro/datasets.jsonl \
      --manifest /Volumes/geana/NAS-devbox/gov2/data.gov.ro-mirror/manifest.jsonl \
      --parsed /Volumes/geana/NAS-devbox/gov2/data.gov.ro-parsed-v5 \
      [--evals eval/runs] [--labels data/data.gov.ro/spike-p10a] [--since 2025-01-01] \
      [--asof YYYY-MM-DD] [--no-csv-scan] [--debug] --out FILE.json

Brief: docs/briefs/P13-quality-analysis.md. Needs the standard library and duckdb.
It reads the parsed folder (catalog.duckdb, enrich.duckdb) and the mirror (only to read CSV bytes).
It makes no network request and writes only the --out file.
Every section has a `source` key: the file or the query that gives the numbers.
"""
import argparse, collections, csv, datetime, glob, hashlib, json, os, re, statistics, sys, time

import duckdb

TABULAR = {'csv', 'xls', 'xlsx', 'ods'}
SAME_FORMAT = {'csv': 'text', 'xls': 'xls', 'xlsx': 'xlsx', 'ods': 'ods'}   # declared format -> detected format
DEBUG = False


def log(*a):
    if DEBUG:
        print('[debug]', *a, file=sys.stderr, flush=True)


def fmt_of(r):
    return (r.get('format') or '').strip().lower().lstrip('.')


def size_of(r):
    try:
        return int(r.get('size'))
    except (TypeError, ValueError):
        return None


def pct(a, b):
    return round(100.0 * a / b, 1) if b else None


def pick(rows, key, n=3, per_org=1):
    """Pick n examples in a stable order: sort by a hash of the key, prefer different organizations."""
    rows = sorted(rows, key=lambda r: hashlib.md5(str(r[key]).encode()).hexdigest())
    out, seen = [], collections.Counter()
    for r in rows:
        if seen[r.get('organization')] < per_org:
            out.append(r)
            seen[r.get('organization')] += 1
            if len(out) == n:
                return out
    for r in rows:
        if r not in out:
            out.append(r)
            if len(out) == n:
                break
    return out


def main():
    global DEBUG
    ap = argparse.ArgumentParser()
    ap.add_argument('--catalog', required=True)
    ap.add_argument('--manifest', required=True)
    ap.add_argument('--parsed', required=True)
    ap.add_argument('--evals', default='eval/runs')
    ap.add_argument('--labels', default='data/data.gov.ro/spike-p10a')
    ap.add_argument('--since', default='2025-01-01', help='the mirror selection date (resource created on or after it)')
    ap.add_argument('--max-mb', type=int, default=10, help='the mirror size limit')
    ap.add_argument('--asof', default=datetime.date.today().isoformat())
    ap.add_argument('--no-csv-scan', action='store_true')
    ap.add_argument('--debug', action='store_true')
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    DEBUG = a.debug
    t0 = time.time()
    asof = datetime.date.fromisoformat(a.asof)

    # ---- load
    datasets = [json.loads(l) for l in open(a.catalog) if l.strip()]
    res_by_id, ds_by_id, org_title = {}, {}, {}
    for p in datasets:
        ds_by_id[p['id']] = p
        o = p.get('organization') or {}
        if o.get('name'):
            org_title[o['name']] = o.get('title') or o['name']
        for r in p.get('resources') or []:
            r['_pkg'] = p['id']
            r['_org'] = o.get('name') or ''
            res_by_id[r['id']] = r
    manifest = {}
    for l in open(a.manifest):
        if l.strip():
            m = json.loads(l)
            manifest[m['resource_id']] = m
    cat = duckdb.connect(os.path.join(a.parsed, 'catalog.duckdb'), read_only=True)
    enr = duckdb.connect(os.path.join(a.parsed, 'enrich.duckdb'), read_only=True)
    log('loaded', len(datasets), 'datasets', len(res_by_id), 'resources', len(manifest), 'manifest rows')

    def url_of(rid):
        return (res_by_id.get(rid) or {}).get('url')

    def otitle(o):
        return org_title.get(o, o)

    out = {'meta': dict(
        generated=datetime.datetime.now().isoformat(timespec='seconds'), asof=a.asof, catalog=a.catalog,
        manifest=a.manifest, parsed=a.parsed, since=a.since, max_mb=a.max_mb)}

    # ---- tables with class
    tbl = {}
    for (tid, rid, issues, reasons, notes, rows, ncols, ppath, tier, kind, creasons) in cat.execute("""
            select t.table_id, t.resource_id, t.issues, t.reasons, t.notes, t.data_rows, t.columns, t.parquet_path, null, null, null
            from main.tables t""").fetchall():
        tbl[tid] = dict(id=tid, rid=rid, issues=set(issues or []), reasons=set(reasons or []), notes=notes or '',
                        rows=rows, ncols=ncols)
    cls_rows = enr.execute("select table_id, kind, tier, reasons from table_class").fetchall()
    for tid, kind, tier, reasons in cls_rows:
        if tid in tbl:
            tbl[tid].update(kind=kind, tier=tier, creasons=list(reasons or []))
    rmeta = {r[0]: r for r in cat.execute(
        "select resource_id, package_id, organization, declared_format, real_format, bytes, sha256, status, error from resources").fetchall()}
    colfmt = collections.defaultdict(set)
    colfmt_cols = collections.Counter()
    for tid, f, n in cat.execute("select table_id, format, count(*) from columns where format <> '' group by 1,2").fetchall():
        if tid in tbl:
            colfmt[tid].add(f)
        colfmt_cols[f] += n
    for t in tbl.values():
        t['org'] = (rmeta.get(t['rid']) or [None] * 3)[2] or (res_by_id.get(t['rid']) or {}).get('_org', '')
        t['pkg'] = (rmeta.get(t['rid']) or [None, None])[1] or (res_by_id.get(t['rid']) or {}).get('_pkg')
        t.setdefault('tier', None)
        t.setdefault('kind', None)
        t.setdefault('creasons', [])
        t['colfmt'] = colfmt.get(t['id'], set())
    ntab = len(tbl)

    # ---- 1. funnel
    all_res = list(res_by_id.values())
    tabular = [r for r in all_res if fmt_of(r) in TABULAR]
    # in scope: replicate mirror-files.py select(): dataset with a resource created since --since; known size within limit
    max_bytes = a.max_mb * 1024 * 1024
    ds_recent = {p['id'] for p in datasets
                 if any((r.get('created') or '')[:10] >= a.since for r in p.get('resources') or [])}
    in_scope = [r for r in tabular if r['_pkg'] in ds_recent and r.get('url')
                and (size_of(r) is None or size_of(r) <= max_bytes)]
    scope_set = {r['id'] for r in in_scope}
    not_scope = [r for r in tabular if r['id'] not in scope_set]
    lost_scope = collections.Counter()
    for r in not_scope:
        if r['_pkg'] not in ds_recent:
            lost_scope['dataset has no resource created since %s' % a.since] += 1
        elif size_of(r) is not None and size_of(r) > max_bytes:
            lost_scope['known size over %d MB' % a.max_mb] += 1
        elif not r.get('url'):
            lost_scope['no URL'] += 1
        else:
            lost_scope['other'] += 1
    scope_ids = {r['id'] for r in in_scope}
    mani_ok = {k for k, m in manifest.items() if m.get('status') == 'ok'}
    mani_status = collections.Counter(m.get('status') for m in manifest.values())
    mani_err = collections.Counter((m.get('status'), (m.get('error') or '')[:60]) for m in manifest.values()
                                   if m.get('status') != 'ok')
    parsed_res = collections.Counter()
    for rid, st, err in cat.execute("select resource_id, status, error from resources").fetchall():
        parsed_res[(st, (err or '')[:40])] += 1
    res_with_tables = {t['rid'] for t in tbl.values()}
    ok_no_table = len([1 for rid in mani_ok if rid in rmeta and rid not in res_with_tables])
    not_in_parsed = len([rid for rid in mani_ok if rid not in rmeta])
    tier_count = collections.Counter(t['tier'] for t in tbl.values())
    kind_tier = collections.Counter((t['kind'], t['tier']) for t in tbl.values())
    tier_loss = collections.Counter()
    for t in tbl.values():
        if t['tier'] != 'A':
            r0 = (t['creasons'] or ['no reason'])[0]
            tier_loss[re.sub(r'\d+(\.\d+)?', 'N', r0)] += 1
    wrong_label = [(rid, rmeta[rid]) for rid in rmeta
                   if rmeta[rid][3] and SAME_FORMAT.get(fmt_of({'format': rmeta[rid][3]})) != rmeta[rid][4]]
    tier_a = [t for t in tbl.values() if t['tier'] == 'A']
    out['funnel'] = dict(
        source='catalog jsonl (resources, formats), manifest.jsonl (status), catalog.duckdb (resources, tables), enrich.duckdb (table_class)',
        steps=[
            dict(step='datasets', count=len(datasets)),
            dict(step='resources', count=len(all_res)),
            dict(step='tabular resources (declared csv, xls, xlsx, ods; dots and case ignored)', count=len(tabular),
                 lost_before=len(all_res) - len(tabular), lost_reason='other formats (xml, pdf, netcdf, txt, ...)'),
            dict(step='in download scope (%s)' % ('created since %s, size known and <= %d MB, or unknown' % (a.since, a.max_mb)),
                 count=len(in_scope), lost_before=len(tabular) - len(in_scope), lost_reasons=dict(lost_scope)),
            dict(step='manifest rows (files requested)', count=len(manifest), note='may differ from scope: the manifest is the truth for what the mirror tried'),
            dict(step='downloaded (status ok)', count=len(mani_ok), lost_before=len(manifest) - len(mani_ok),
                 lost_reasons={'%s: %s' % k: v for k, v in mani_err.items()}),
            dict(step='parsed with one table or more', count=len(res_with_tables),
                 lost_before=len(mani_ok) - len(res_with_tables),
                 lost_reasons={'ok in manifest, status in catalog.duckdb: %s %s' % k: v for k, v in parsed_res.items() if k[0] != 'ok'},
                 note='%d downloaded files are not in catalog.duckdb (another parse scope)' % not_in_parsed),
            dict(step='tables', count=ntab),
            dict(step='tier A tables', count=len(tier_a), share_of_tables=pct(len(tier_a), ntab),
                 lost_before=ntab - len(tier_a), lost_reasons=dict(tier_loss.most_common(15)),
                 note='first reason of each table that is not tier A, numbers replaced by N'),
        ],
        tables_by_kind_tier=['%s/%s: %d' % (k[0], k[1], v) for k, v in sorted(kind_tier.items(), key=lambda x: -x[1])],
        tier_counts=dict(tier_count),
        tier_a_resources=len({t['rid'] for t in tier_a}),
        tier_a_datasets=len({t['pkg'] for t in tier_a}),
        tier_a_organizations=len({t['org'] for t in tier_a}),
        datasets_with_a_tabular_resource=len({r['_pkg'] for r in tabular}),
        datasets_with_a_downloaded_resource=len({res_by_id[r]['_pkg'] for r in mani_ok if r in res_by_id}),
        datasets_with_a_table=len({t['pkg'] for t in tbl.values()}),
        organizations_in_catalog=len({p.get('organization', {}) and p['organization'].get('name') for p in datasets}),
        resources_with_a_wrong_format_label=len(wrong_label),
    )

    # ---- 2. formats
    label_variants = collections.Counter((r.get('format') or '') for r in all_res)
    canon = {'XML', 'XLSX', 'XLS', 'CSV', 'TXT', 'PDF', 'ODT', 'ODS', 'JSON', 'DOC', 'DOCX', 'ZIP', 'KMZ', 'SHP'}
    matrix = collections.Counter((fmt_of({'format': m[3]}), m[4]) for m in rmeta.values())
    liars = [dict(resource_id=rid, organization=m[2], declared=m[3], detected=m[4], url=url_of(rid), status=m[7])
             for rid, m in rmeta.items() if m[3] and SAME_FORMAT.get(fmt_of({'format': m[3]})) != m[4]]
    liar_kinds = collections.Counter((x['declared'], x['detected']) for x in liars)
    liar_examples = {}
    for k in liar_kinds:
        liar_examples['%s -> %s' % k] = [dict(resource_id=x['resource_id'], url=x['url'], status=x['status'])
                                         for x in pick([y for y in liars if (y['declared'], y['detected']) == k], 'resource_id', 3)]
    # CSV encoding scan (reads the mirror files)
    csv_scan = None
    if not a.no_csv_scan:
        mdir = os.path.dirname(a.manifest)
        cnt, ex = collections.Counter(), collections.defaultdict(list)
        t1 = time.time()
        try:
            for rid, m in rmeta.items():
                if m[4] != 'text':
                    continue
                files = [f for f in glob.glob(os.path.join(mdir, rid, '*')) if not f.endswith('.part')]
                if not files:
                    cnt['file not found'] += 1
                    continue
                raw = open(files[0], 'rb').read()
                if raw.startswith(b'\xef\xbb\xbf'):
                    k = 'utf-8 with BOM'
                elif raw.startswith((b'\xff\xfe', b'\xfe\xff')):
                    k = 'utf-16'
                else:
                    try:
                        raw.decode('utf-8')
                        k = 'utf-8' if any(b > 127 for b in raw[:2_000_000]) else 'ascii only'
                    except UnicodeDecodeError:
                        k = 'not utf-8 (single-byte code page, for example cp1250)'
                cnt[k] += 1
                if len(ex[k]) < 40:
                    ex[k].append(dict(resource_id=rid, url=url_of(rid)))
            csv_scan = dict(source='first file of each mirror folder whose detected format is text; %.1f s' % (time.time() - t1),
                            counts=dict(cnt),
                            examples={k: pick(v, 'resource_id', 3) for k, v in ex.items() if k.startswith('not') or 'BOM' in k})
        except Exception as e:      # slow or missing disk: report, do not fail
            csv_scan = dict(error=repr(e))
    out['formats'] = dict(
        source='catalog jsonl (declared), catalog.duckdb resources.real_format (detected from the first bytes), mirror files (CSV scan)',
        declared_label_variants=len(label_variants), declared_label_top=label_variants.most_common(25),
        resources_with_dirty_label=sum(v for k, v in label_variants.items() if k and k.startswith('.') or k.endswith('.')),
        resources_without_label=label_variants.get('', 0),
        declared_vs_detected={'%s | %s' % k: v for k, v in sorted(matrix.items(), key=lambda x: -x[1])},
        files_checked=len(rmeta), files_with_wrong_label=len(liars), wrong_label_share=pct(len(liars), len(rmeta)),
        wrong_label_by_kind={'%s -> %s' % k: v for k, v in liar_kinds.most_common()},
        wrong_label_examples=liar_examples,
        wrong_label_not_parsed=sum(1 for x in liars if x['resource_id'] not in res_with_tables),
        csv_encoding=csv_scan)

    # ---- 4. defects (before orgs, orgs use the classes)
    def has_reason(t, pat):
        return any(re.search(pat, x) for x in t['reasons']) or any(re.search(pat, x) for x in t['creasons'])
    classes = [
        ('title_rows', 'Title or note rows above the header', lambda t: 'title_rows' in t['issues']),
        ('merged_or_multi_row_header', 'Merged or multi-row header', lambda t: bool(t['issues'] & {'merged_header', 'multi_row_header'})),
        ('code_rows', 'A row of column codes under or in place of the header', lambda t: bool(t['issues'] & {'code_row', 'code_row_header'})),
        ('totals_rows', 'A totals row inside the data', lambda t: 'totals_row' in t['issues']),
        ('numbers_stored_as_text', 'Numbers stored as text with a thousands separator or a decimal comma (converted by the parser, or left as text)', lambda t: bool(t['colfmt'] & {'ro_thousands', 'ro_decimal', 'ro_percent', 'en_thousands'}) or has_reason(t, r'hold (amounts|numbers) as text')),
        ('amounts_as_text_left', 'Amount columns left as text (tier-B reason; the parser could not convert them)', lambda t: has_reason(t, r'hold (amounts|numbers) as text')),
        ('romanian_number_format', 'Romanian numbers (ro_thousands, ro_decimal, ro_percent)', lambda t: bool(t['colfmt'] & {'ro_thousands', 'ro_decimal', 'ro_percent'})),
        ('english_number_format', 'English thousands separator (en_thousands)', lambda t: 'en_thousands' in t['colfmt']),
        ('dash_or_na_for_empty', 'A dash, n/a, IE or NE in a number column (clean_number)', lambda t: 'clean_number' in t['colfmt']),
        ('ambiguous_numbers', 'Comma or point is ambiguous', lambda t: 'ambiguous_number' in t['issues'] or has_reason(t, r'ambiguous numbers')),
        ('lost_letters_in_header', 'Header cells with a lost letter (? or U+FFFD): damaged encoding', lambda t: has_reason(t, r'lost letter')),
        ('wide_sparse', 'Sparse or empty columns, sparse header', lambda t: bool(t['issues'] & {'sparse_columns_dropped', 'empty_columns'}) or bool(t['reasons'] & {'sparse', 'sparse_header'})),
        ('lost_header_cells', 'Blank header cells or no header (columns named col_N)', lambda t: bool(t['issues'] & {'blank_header_cells', 'no_header'})),
        ('header_taken_from_data', 'Header cells that look like data values', lambda t: has_reason(t, r'look like data values')),
        ('category_written_once', 'Category written once (merged cell or fill-down needed)', lambda t: bool(t['issues'] & {'merged_cells_filled', 'implicit_fill_down'}) or has_reason(t, r'mostly blank')),
        ('notes_below', 'Notes below the data', lambda t: 'notes_below' in t['issues']),
        ('transposed_or_years_as_columns', 'Transposed table, or years as columns', lambda t: bool(t['issues'] & {'transposed', 'years_as_columns'})),
        ('csv_rows_lost_then_recovered', 'CSV rows that DuckDB could not read (recovered by the Python reader)', lambda t: 'csv_rows_recovered' in t['issues']),
    ]
    explain = {
        'title_rows': lambda t: 'title above the header: %s' % t['notes'][:110],
        'merged_or_multi_row_header': lambda t: 'header of several rows or merged cells: %s' % t['notes'][:110],
        'code_rows': lambda t: 'a row of codes next to the header: %s' % t['notes'][:110],
        'totals_rows': lambda t: 'a totals row among the data rows: %s' % t['notes'][:110],
        'lost_letters_in_header': lambda t: ('; '.join(x for x in t['creasons'] if 'lost letter' in x))[:140] + ' | ' + t['notes'][:80],
    }
    num_note = lambda t: ('columns read as text, then converted (%s)' % ', '.join(sorted(t['colfmt'])) if t['colfmt'] else 'amount columns left as text') + ' | ' + t['notes'][:80]
    for k in ('numbers_stored_as_text', 'romanian_number_format', 'english_number_format', 'dash_or_na_for_empty'):
        explain[k] = num_note
    for k, txt in (('wide_sparse', 'sparse or empty columns'), ('lost_header_cells', 'blank header cells or no header'),
                   ('category_written_once', 'a category cell written once, other rows blank'), ('notes_below', 'notes below the data'),
                   ('transposed_or_years_as_columns', 'transposed table or years as columns'), ('header_taken_from_data', 'header taken from a data row'),
                   ('ambiguous_numbers', 'comma or point is ambiguous'), ('amounts_as_text_left', 'amounts left as text'),
                   ('csv_rows_lost_then_recovered', 'CSV rows that DuckDB dropped; the Python reader got them back')):
        explain[k] = (lambda txt: lambda t: '%s (%d columns, %d rows) | %s' % (txt, t['ncols'] or 0, t['rows'] or 0, t['notes'][:80]))(txt)
    class_members = {}
    defects = {}
    for key, desc, fn in classes:
        mem = [t for t in tbl.values() if fn(t)]
        class_members[key] = {t['id'] for t in mem}
        ex = pick([dict(t, organization=t['org']) for t in mem], 'id', 3)
        defects[key] = dict(description=desc, tables=len(mem), share_of_tables=pct(len(mem), ntab),
                            tables_tier_a=sum(1 for t in mem if t['tier'] == 'A'),
                            tables_not_tier_a=sum(1 for t in mem if t['tier'] != 'A'),
                            examples=[dict(table_id=t['id'], organization=t['org'], url=url_of(t['rid']),
                                           note=explain[key](t))
                                      for t in ex])
    out['defects'] = dict(
        source='catalog.duckdb tables.issues and tables.reasons, columns.format; enrich.duckdb table_class.reasons. One table can have several defects.',
        tables_total=ntab, classes=defects,
        number_format_columns={k: v for k, v in colfmt_cols.items()},
        parser_issue_counts=dict(collections.Counter(i for t in tbl.values() for i in t['issues']).most_common()),
        parser_reason_counts=dict(collections.Counter(i for t in tbl.values() for i in t['reasons']).most_common()))

    # ---- 3. organizations
    org_ds = collections.defaultdict(list)
    for p in datasets:
        org_ds[(p.get('organization') or {}).get('name') or ''].append(p)
    orgs = []
    t_by_org = collections.defaultdict(list)
    for t in tbl.values():
        t_by_org[t['org']].append(t)
    for o, ps in org_ds.items():
        rs = [r for p in ps for r in p.get('resources') or []]
        ts = t_by_org.get(o, [])
        dc = collections.Counter()
        for k, mem in class_members.items():
            n = sum(1 for t in ts if t['id'] in mem)
            if n:
                dc[k] = n
        lm = [(r.get('last_modified') or r.get('created') or '')[:10] for r in rs]
        mm = [(p.get('metadata_modified') or '')[:10] for p in ps]
        orgs.append(dict(
            organization=o, title=otitle(o), datasets=len(ps), resources=len(rs),
            tabular_resources=sum(1 for r in rs if fmt_of(r) in TABULAR),
            downloaded=sum(1 for r in rs if r['id'] in mani_ok),
            files_parsed=len({t['rid'] for t in ts}), tables=len(ts),
            tier_a=sum(1 for t in ts if t['tier'] == 'A'),
            tier_a_share=pct(sum(1 for t in ts if t['tier'] == 'A'), len(ts)),
            top_defects=[dict(defect=k, tables=v, share=pct(v, len(ts))) for k, v in dc.most_common(3)],
            last_update=max([x for x in lm + mm if x] or ['']),
            last_resource_modified=max([x for x in lm if x] or ['']),
        ))
    orgs.sort(key=lambda x: -x['tables'])
    elig = [x for x in orgs if x['tables'] >= 20]
    best = sorted(elig, key=lambda x: (-x['tier_a_share'], -x['tables']))[:15]
    worst = sorted(elig, key=lambda x: (x['tier_a_share'], -x['tables']))[:15]
    out['organizations'] = dict(
        source='catalog jsonl, catalog.duckdb tables/resources, enrich.duckdb table_class; share = tier-A tables / tables of the organization',
        organizations=len(orgs), with_tables=sum(1 for x in orgs if x['tables']), with_20_tables_or_more=len(elig),
        best_15=best, worst_15=worst, all=orgs)

    # ---- 5. series
    srows = enr.execute("""select series_id, organization, title, members, first_period, last_period, weak_members, dup_periods,
                           cols_added, cols_removed, cols_renamed, drift_examples, dup_content, repeated from series""").fetchall()
    smem = enr.execute("select series_id, table_id, period, issues, duplicate_of from series_members").fetchall()
    pk_of_series = collections.defaultdict(set)
    mem_tables = collections.defaultdict(list)
    iss = collections.Counter()
    rep_by_series = collections.Counter()
    dup_by_series = collections.Counter()
    for sid, tid, per, issues, dof in smem:
        t = tbl.get(tid)
        if t:
            pk_of_series[sid].add(t['pkg'])
        mem_tables[sid].append(tid)
        for i in issues or []:
            iss[i] += 1
            if i == 'repeated_content':
                rep_by_series[sid] += 1
        if dof:
            dup_by_series[sid] += 1
    sinfo = {r[0]: r for r in srows}

    def s_ex(sid, extra=None):
        r = sinfo[sid]
        d = dict(series_id=sid, organization=r[1], title=r[2], members=r[3], first_period=r[4], last_period=r[5])
        if extra:
            d.update(extra)
        first = (mem_tables.get(sid) or [None])[0]
        if first and first in tbl:
            d['example_url'] = url_of(tbl[first]['rid'])
        return d
    cross = [sid for sid, p in pk_of_series.items() if len(p) > 1]
    drift = [r for r in srows if (r[8] or r[9] or r[10])]
    sizes = [r[3] for r in srows]
    # duplicate files by sha256 over the manifest
    by_sha = collections.defaultdict(list)
    for rid, m in manifest.items():
        if m.get('status') == 'ok' and m.get('sha256'):
            by_sha[m['sha256']].append(rid)
    dup_groups = {k: v for k, v in by_sha.items() if len(v) > 1}
    dup_cross_ds = [k for k, v in dup_groups.items() if len({(res_by_id.get(x) or {}).get('_pkg') for x in v}) > 1]
    dup_sorted = sorted(dup_groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    rep_series = [s for s, n in rep_by_series.most_common()]
    out['series'] = dict(
        source='enrich.duckdb series, series_members; manifest.jsonl sha256 for duplicate files',
        series=len(srows), members=len(smem), members_per_series=dict(median=statistics.median(sizes) if sizes else None, max=max(sizes) if sizes else None,
                                                                      series_with_10_or_more=sum(1 for s in sizes if s >= 10)),
        series_across_datasets=len(cross),
        series_across_datasets_examples=[s_ex(s, dict(datasets=len(pk_of_series[s]))) for s in cross[:5]],
        header_drift=dict(series_with_drift=len(drift),
                          columns_added=sum(r[8] or 0 for r in srows), columns_removed=sum(r[9] or 0 for r in srows),
                          columns_renamed=sum(r[10] or 0 for r in srows),
                          series_with_added=sum(1 for r in srows if r[8]), series_with_removed=sum(1 for r in srows if r[9]),
                          series_with_renamed=sum(1 for r in srows if r[10]),
                          examples=[s_ex(r[0], dict(drift=list(r[11] or [])[:4])) for r in sorted(drift, key=lambda r: -((r[8] or 0) + (r[9] or 0) + (r[10] or 0)))[:5]]),
        duplicate_files=dict(groups=len(dup_groups), surplus_files=sum(len(v) - 1 for v in dup_groups.values()),
                             groups_across_datasets=len(dup_cross_ds),
                             examples=[dict(sha256=k[:12], files=len(v), urls=[url_of(x) for x in v[:3]]) for k, v in dup_sorted[:5]]),
        duplicate_period_members=iss.get('duplicate_period', 0),
        duplicate_content_members=sum(1 for m in smem if m[4]),
        duplicate_content_examples=[s_ex(s, dict(members_with_same_content=n)) for s, n in dup_by_series.most_common(5)],
        repeated_content_members=iss.get('repeated_content', 0), series_with_repeated_content=len(rep_by_series),
        repeated_content_examples=[s_ex(s, dict(repeated_members=rep_by_series[s])) for s in rep_series[:5]],
        weak_members=sum(r[6] or 0 for r in srows),
    )

    # ---- 6. freshness
    by_year = collections.Counter()
    by_year_created = collections.Counter()
    for r in all_res:
        by_year[(r.get('last_modified') or r.get('created') or '')[:4] or 'none'] += 1
        by_year_created[(r.get('created') or '')[:4] or 'none'] += 1
    cutoff = asof.replace(year=asof.year - 2).isoformat()
    stale, stale_res = [], 0
    newest = {}
    for p in datasets:
        d = max([(p.get('metadata_modified') or '')[:10]] + [(r.get('last_modified') or r.get('created') or '')[:10] for r in p.get('resources') or []])
        newest[p['id']] = d
        if d and d < cutoff:
            stale.append(p)
    stale_tab = sum(1 for p in stale if any(fmt_of(r) in TABULAR for r in p.get('resources') or []))
    oldest_ex = sorted(stale, key=lambda p: newest[p['id']])[:5]
    out['freshness'] = dict(
        source='catalog jsonl: resource last_modified (created when empty); dataset date = latest of metadata_modified and resource dates',
        asof=a.asof, resources_by_last_modified_year=dict(sorted(by_year.items())),
        resources_by_created_year=dict(sorted(by_year_created.items())),
        datasets_not_updated_for_2_years=len(stale), share=pct(len(stale), len(datasets)),
        stale_datasets_with_tabular_resource=stale_tab,
        stale_cutoff=cutoff,
        datasets_by_latest_update_year=dict(sorted(collections.Counter((d or 'none')[:4] for d in newest.values()).items())),
        stale_examples=[dict(dataset=p['name'], organization=(p.get('organization') or {}).get('name'), latest_update=newest[p['id']],
                             url='https://data.gov.ro/dataset/%s' % p['name']) for p in oldest_ex],
        stale_share_by_organization_top=sorted(
            [dict(organization=o, datasets=len(ps), stale=sum(1 for p in ps if newest[p['id']] < cutoff))
             for o, ps in org_ds.items() if len(ps) >= 10], key=lambda x: -x['stale'] / x['datasets'])[:10])

    # ---- 7. usability for an assistant
    labels = []
    for f in sorted(glob.glob(os.path.join(a.labels, 'labels-tierA-*.csv'))):
        rows = list(csv.DictReader(open(f, newline='', encoding='utf-8')))
        ucol = 'usable_final' if rows and 'usable_final' in rows[0] else 'usable'
        c = collections.Counter((r.get(ucol) or r.get('usable') or '').strip() for r in rows)
        n = len(rows)
        labels.append(dict(file=os.path.basename(f), split=rows[0].get('split') if rows else None, sample_size=n, column=ucol,
                           counts=dict(c), yes_share=pct(c.get('yes', 0), n), yes_or_partly_share=pct(c.get('yes', 0) + c.get('partly', 0), n)))
    runs = []
    for d in sorted(glob.glob(os.path.join(a.evals, '*'))):
        try:
            ans = json.load(open(os.path.join(d, 'answers.json')))
            gl = open(os.path.join(d, 'grade.txt')).read().splitlines()
            by_type = {}
            for l in gl:
                m = re.match(r'^(\w+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+([\d.]+)%', l)
                if m:
                    by_type[m.group(1)] = dict(questions=int(m.group(2)), right=int(m.group(3)), share=float(m.group(7)))
            tot = by_type.get('TOTAL', {})
            tc = [x.get('tool_calls') or 0 for x in ans]
            runs.append(dict(run=os.path.basename(d), questions=len(ans), right_by_grader=tot.get('right'), right_share_by_grader=tot.get('share'),
                             by_type=by_type, tool_calls_mean=round(statistics.mean(tc), 2) if tc else None,
                             tool_calls_median=statistics.median(tc) if tc else None, tool_calls_max=max(tc) if tc else None,
                             answers_with_run_sql=sum(1 for x in ans if x.get('used_run_sql')),
                             refused=sum(1 for x in ans if x.get('refused')), cited=sum(1 for x in ans if x.get('cited')),
                             note='grader result; the by-hand check of Opus is in docs/ACTIVITY.md (v4: 37 of 40, v5: 56 of 60)'))
        except Exception as e:
            runs.append(dict(run=os.path.basename(d), error=repr(e)))
    out['usability'] = dict(source='%s/labels-tierA-*.csv (labels by hand; only tier-A tables); %s/*/grade.txt and answers.json' % (a.labels, a.evals),
                            tier_a_labels=labels, question_runs=runs,
                            note='The label samples are small and were drawn from earlier parser versions (tuning, holdout, fresh); the tier-A share changed since.')

    # ---- 8. licences
    lic = collections.Counter(((p.get('license_title') or p.get('license_id') or 'none')) for p in datasets)
    lic_tier = collections.Counter()
    for t in tier_a:
        p = ds_by_id.get(t['pkg'])
        if p:
            lic_tier[(p.get('license_title') or p.get('license_id') or 'none')] += 1
    out['licences'] = dict(source='catalog jsonl license_title (license_id when empty)', datasets_by_licence=dict(lic.most_common()),
                           open_datasets=sum(1 for p in datasets if p.get('isopen')), tier_a_tables_by_licence=dict(lic_tier.most_common()))

    out['meta']['seconds'] = round(time.time() - t0, 1)
    with open(a.out, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    fu = out['funnel']['steps']
    print('quality-report: %.1f s, %d bytes -> %s' % (time.time() - t0, os.path.getsize(a.out), a.out))
    for s in fu:
        print('  %-80s %7d' % (s['step'][:80], s['count']))
    print('  tier A share of tables: %s%%; wrong-label files: %d; series: %d; stale datasets: %d' % (
        pct(len(tier_a), ntab), len(liars), len(srows), len(stale)))


if __name__ == '__main__':
    main()
