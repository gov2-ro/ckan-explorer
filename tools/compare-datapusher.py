"""Compare our header with the DataPusher field list, per resource (read only).

Usage (needs duckdb): python3 -I tools/compare-datapusher.py --catalog DIR/catalog.duckdb [--examples N]
Reads the table `datapusher` of a parse-tables.py catalog and sorts each resource into one class.
The DataPusher list is a check, not a ground truth: it takes code rows and uses wrong code pages.
"""
import argparse, collections, random, re

import duckdb

FIX = str.maketrans({'þ': 'ţ', 'ã': 'ă', 'º': 'ş', 'ª': 'Ş', 'Þ': 'Ţ', 'Ã': 'Ă'})
WORSE = ('ours joined an extra row (multi-row header)', 'ours duplicate names (merged fill)')


def norm(x):
    return re.sub(r'[\W_]+', '', str(x).lower())


def classify(dp, ours, status):
    dp = [x for x in (dp or []) if norm(x)]
    ours = [x for x in (ours or []) if norm(x)]
    A, O = [norm(x) for x in dp], [norm(x) for x in ours]
    if not ours:
        return 'ours: no table (%s)' % status
    if list(dict.fromkeys(A)) == list(dict.fromkeys(O)):
        return 'same'
    if all(re.fullmatch(r'(c|co|col|column|field)?\d+(=.*)?', a) for a in A):
        return 'DP took a column-code row (ours better)'
    if [norm(str(x).translate(FIX)) for x in dp] == O or set(norm(str(x).translate(FIX)) for x in dp) == set(O):
        return 'DP wrong code page (ours better)'
    if any(' / ' in str(o) for o in ours) and all(any(norm(o).startswith(a) for o in ours) for a in A if a):
        return 'ours joined an extra row (multi-row header)'
    if len(set(O)) < len(O) and set(A) <= set(O):
        return 'ours duplicate names (merged fill)'
    j = len(set(A) & set(O)) / max(1, len(set(A) | set(O)))
    return 'other, overlap>=0.5' if j >= .5 else 'other, overlap<0.5'


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--catalog', required=True)
    ap.add_argument('--examples', type=int, default=0, help='print N random examples of class "other, overlap<0.5"')
    a = ap.parse_args()
    c = duckdb.connect(a.catalog, read_only=True)
    rows = c.execute("select d.resource_id, d.datapusher_fields, d.our_header, r.status from datapusher d "
                     "join resources r on r.resource_id = d.resource_id").fetchall()
    cat, ex = collections.Counter(), collections.defaultdict(list)
    for rid, dp, ours, st in rows:
        k = classify(dp, ours, st)
        cat[k] += 1
        ex[k].append((rid, dp[:5] if dp else dp, ours[:5] if ours else ours))
    print('resources with a DataPusher list: %d' % len(rows))
    for k, v in cat.most_common():
        print('%5d  %s' % (v, k))
    worse = sum(v for k, v in cat.items() if k.startswith('ours: no table') or k in WORSE)
    print('%5d  ours worse (no table + joined row + duplicate names)' % worse)
    random.seed(1)
    for z in random.sample(ex['other, overlap<0.5'], min(a.examples, len(ex['other, overlap<0.5']))):
        print('\n', z[0], '\n  DP :', z[1], '\n  OUR:', z[2])


if __name__ == '__main__':
    main()
