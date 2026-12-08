"""Grades the answers of an assistant against eval/questions.json (P12b). Needs only the Python standard library.

Usage:
  python tools/grade-eval.py ANSWERS.json [--questions eval/questions.json] [--detail] [--json]
The report has one table for each set (the "set" field of a question: v1 or v2) and one for all questions.
A questions file without answers for a set gives "wrong" for each of its questions; grade a run on one set with --set.

ANSWERS.json is a list of {"id": "q01", "answer": "<text>", "refused": false, "cited": true}.
  refused: the assistant said "no data" or a tool refused, and the assistant did not give a number.
  cited: the answer quotes the source (the citation sentence, or the dataset or file URL).

Score of one question:
  right    the answer holds every expected value (numbers inside the tolerance) and cites the source;
           or a refusal was expected and the assistant refused.
  partly   all expected values are there but without a citation, or at least half of the expected values are there.
  wrong    the values are missing or wrong, or the assistant gave a value where a refusal was expected.
  refused  the assistant refused, but the data exists.
A question without an answer in the file counts as wrong.
Numbers are read from the text: "20.368", "20,368", "20 368" and "20368" all read as 20368; "9,06" and "9.06" read as 9.06.
A share (0 to 1) also matches the percent form (0.73 and 73).
A number before a scale word ("18,97 mld", "35.0M") reads as the full number, within 0.5%.
In a table row, a period label ("2025-01", "2023-Q1") does not count, and another label counts when half of its words, its name in quotes ("CFR") or its initials (CNAIR) are there.
"""
import argparse, json, re, sys, unicodedata

NUM = re.compile(r'\d{1,3}(?:[   .,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?')


def numbers(text):
    """All readings of all numbers in the text."""
    out = []
    for m in NUM.finditer(text or ''):
        t = m.group(0)
        digits = re.sub(r'[   .,]', '', t)
        out.append(float(digits))
        last = max(t.rfind('.'), t.rfind(','))
        if last > 0 and t[last + 1:].isdigit():
            out.append(float(re.sub(r'[   .,]', '', t[:last]) + '.' + t[last + 1:]))
    return out


SCALED = re.compile(r'(\d+(?:[.,]\d+)?)\s*(mld|miliard\w*|bn|billion\w*|mil|milioan\w*|million\w*|m)\b', re.I)


def scaled(text):
    """Numbers before a scale word ("18,97 mld", "35.0M", "1.2 million"), read as the full number."""
    out = []
    for m in SCALED.finditer(text or ''):
        f = 1e9 if m.group(2).lower().startswith(('mld', 'miliard', 'bn', 'billion')) else 1e6
        out.append(float(m.group(1).replace(',', '.')) * f)
    return out


def all_numbers(text):
    """(value, rounded) pairs: the plain readings, the readings of each word alone ("T1 2023 289.031" must not
    read as "1 202" and "3 289 031"), and the scaled numbers, which the writer rounded."""
    plain = numbers(text) + [x for w in (text or '').split() for x in numbers(w)]
    return [(x, False) for x in plain] + [(x, True) for x in scaled(text)]


def norm(s):
    s = unicodedata.normalize('NFKD', str(s).replace(' ', ' ')).lower()
    s = ''.join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r'[^a-z0-9]+', ' ', s).strip()


def has_text(item, text_norm):
    """The item is in the text; a part in brackets is optional."""
    return norm(item) in text_norm or norm(re.sub(r'\(.*?\)', '', str(item))) in text_norm


def close(x, v, tol, rounded=False):
    if rounded:               # "18,97 mld": 3-4 significant digits
        return abs(x - v) <= abs(v) * 0.005
    tol = tol or {}
    if 'abs' in tol:
        return abs(x - v) <= tol['abs']
    return abs(x - v) <= abs(v) * tol.get('rel', 0)


def has_number(nums, v, tol):
    """nums: (value, rounded) pairs from all_numbers."""
    if any(close(x, v, tol, r) for x, r in nums):
        return True
    if 0 < abs(v) <= 1:       # a share, written as percent
        return any(close(x / 100, v, tol, r) for x, r in nums)
    return False


SYNONYMS = {'feminin': ('female', 'women', 'woman', 'femei'), 'masculin': ('male', 'men', 'man', 'barbati'),
            'urban': ('urban', 'urbana'), 'rural': ('rural', 'rurala')}      # a label of the key -> other words for it (P12b4)


PERIOD = re.compile(r'^\d{4}(-(\d{2}|q[1-4]|s[12])(-\d{2})?)?$', re.I)


def label_ok(cell, text_norm):
    """A text cell of a table row is a label. A period label ("2025-01", "2023-Q1") has many written forms
    ("ianuarie", "T1 2023"), so it does not count. Another label counts when the text holds it,
    or half or more of its words of 3 letters or more, or a synonym from SYNONYMS (`female` for `Feminin`)."""
    if PERIOD.match(str(cell).strip()) or has_text(cell, text_norm):
        return True
    have = set(text_norm.split())
    if any(w in have for w in SYNONYMS.get(norm(cell), ())):
        return True
    words = [w for w in norm(cell).split() if len(w) >= 3]
    if words and sum(1 for w in words if w in have) / len(words) >= 0.5:
        return True
    quoted = [norm(x) for x in re.findall(r'["„“”«»]([^"„“”«»]{2,})["„“”«»]', str(cell))]
    initials = ''.join(w[0] for w in words if w not in ('sector', 'societatea'))
    return any(x and x in have for x in quoted) or (len(initials) >= 3 and initials in have)


def cell_ok(cell, nums, text_norm, tol):
    if isinstance(cell, bool) or cell is None:
        return True
    if isinstance(cell, (int, float)):
        return has_number(nums, float(cell), tol)
    return not norm(cell) or label_ok(cell, text_norm)


def grade(q, a):
    exp = q['expected']
    if a is None:
        return 'wrong', 'no answer'
    if q['expect_refusal']:
        return ('right', 'refused as expected') if a.get('refused') else ('wrong', 'gave an answer where a refusal was expected')
    if a.get('refused'):
        return 'refused', 'the assistant refused'
    text = a.get('answer') or ''
    nums, tn = all_numbers(text), norm(text)
    tol = exp.get('tolerance')
    if exp['type'] == 'value':
        hit = 1.0 if has_number(nums, float(exp['value']), tol) else 0.0
    elif exp['type'] == 'list':
        items = exp['items']
        hit = sum(1 for i in items if has_text(i, tn)) / len(items)
    else:
        rows = exp['rows']
        hit = sum(1 for r in rows if all(cell_ok(c, nums, tn, tol) for c in r)) / len(rows)
    if hit == 1.0:
        return ('right', 'all values found') if a.get('cited') else ('partly', 'all values found, no citation')
    if hit >= 0.5:
        return 'partly', '%.0f%% of the expected values found' % (hit * 100)
    return 'wrong', 'expected values not found'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('answers')
    ap.add_argument('--questions', default='eval/questions.json')
    ap.add_argument('--detail', action='store_true', help='print one line per question')
    ap.add_argument('--set', help='grade only the questions of this set (v1 or v2)')
    ap.add_argument('--json', action='store_true', help='print the result as JSON')
    a = ap.parse_args()
    qs = json.load(open(a.questions))
    if a.set:
        qs = [q for q in qs if q.get('set', 'v1') == a.set]
    ans = {x['id']: x for x in json.load(open(a.answers))}
    scores = []
    for q in qs:
        s, why = grade(q, ans.get(q['id']))
        scores.append((q, s, why))
    def table(items):
        cats = {}
        for q, s, _ in items:
            d = cats.setdefault(q['category'], {'n': 0, 'right': 0, 'partly': 0, 'wrong': 0, 'refused': 0})
            d['n'] += 1
            d[s] += 1
        total = {k: sum(d[k] for d in cats.values()) for k in ('n', 'right', 'partly', 'wrong', 'refused')}
        return cats, total
    sets = sorted({q.get('set', 'v1') for q, _, _ in scores})        # a question without "set" belongs to v1
    per_set = {name: table([x for x in scores if x[0].get('set', 'v1') == name]) for name in sets}
    cats, total = table(scores)
    result = {'sets': {n: {'categories': c, 'total': t} for n, (c, t) in per_set.items()}, 'categories': cats, 'total': total,
              'questions': [{'id': q['id'], 'set': q.get('set', 'v1'), 'score': s, 'why': w} for q, s, w in scores]}
    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return
    if a.detail:
        for q, s, w in scores:
            print('%-4s %-8s %s' % (q['id'], s, w))
        print()
    head = '%-14s %3s %6s %6s %6s %7s   %s' % ('category', 'n', 'right', 'partly', 'wrong', 'refused', 'right share')
    for name, (c, t) in list(per_set.items()) + [('all sets', (cats, total))]:
        print('set %s' % name)
        print(head)
        for cat, d in list(c.items()) + [('TOTAL', t)]:
            print('%-14s %3d %6d %6d %6d %7d   %5.1f%%' % (cat, d['n'], d['right'], d['partly'], d['wrong'], d['refused'], 100.0 * d['right'] / d['n']))
        print()


if __name__ == '__main__':
    main()
