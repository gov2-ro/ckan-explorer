#!/usr/bin/env python3
"""P12d: compare the ground-truth SQL of eval/questions.json on two parsed folders.

Usage: python3 tools/check-ground-truth.py --base DIR --new DIR [--questions eval/questions.json]

The SQL reads read_parquet('tables/...'). The script runs it once with the working directory set to
each folder, and prints one line for each question and a total. Exit code 0 if no result changed.
"""
import argparse, json, os, sys

import duckdb


def run_all(folder, questions):
    old = os.getcwd()
    out = {}
    os.chdir(folder)
    try:
        con = duckdb.connect()
        for q in questions:
            sql = q.get('ground_truth_sql')
            if not sql:
                out[q['id']] = '(no sql)'
                continue
            try:
                rows = con.execute(sql).fetchall()
                out[q['id']] = json.dumps(rows[:8], default=str, ensure_ascii=False)[:160]
            except Exception as e:
                out[q['id']] = 'ERROR ' + str(e).split('\n')[0][:120]
    finally:
        os.chdir(old)
    return out


def compare(base, new, questions):
    """Return (same ids, changed ids, results of base, results of new)."""
    rb, rn = run_all(base, questions), run_all(new, questions)
    ids = [q['id'] for q in questions]
    changed = [i for i in ids if rb[i] != rn[i]]
    return [i for i in ids if i not in changed], changed, rb, rn


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--base', required=True)
    ap.add_argument('--new', required=True)
    ap.add_argument('--questions', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'eval', 'questions.json'))
    ap.add_argument('--json', help='write the changed questions to this file')
    a = ap.parse_args(argv)
    q = json.load(open(a.questions))
    q = q if isinstance(q, list) else q['questions']
    same, changed, rb, rn = compare(os.path.abspath(a.base), os.path.abspath(a.new), q)
    for x in q:
        i = x['id']
        print(i, 'same' if i in same else 'CHANGED')
        if i in changed:
            print('  base', rb[i]); print('  new ', rn[i])
    print('questions %d | same %d | changed %d' % (len(q), len(same), len(changed)))
    if a.json:
        json.dump({'questions': len(q), 'same': len(same), 'changed': changed}, open(a.json, 'w'))
    return 1 if changed else 0


if __name__ == '__main__':
    sys.exit(main())
