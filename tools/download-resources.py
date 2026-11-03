"""Download every resource file of a CKAN package_search result.

Usage: python tools/download-resources.py <package_search.json> <out_dir>

Input: the JSON that `.../api/3/action/package_search?q=...&fq=...&rows=1000` returns.
Output: <out_dir>/<dataset name>/<resource id 8>-<file name>, and <out_dir>/packages.json.
The script skips complete files, so a second run resumes. It needs only the standard library.
First use: data.gov.ro, q=seap e-licitatie achizitii publice, organization agentia-pentru-agenda-digitala-a-romaniei.
"""
import json, os, sys, re, shutil, urllib.request
from urllib.parse import urlparse, unquote
src, out = sys.argv[1], sys.argv[2]
pk = json.load(open(src))['result']['results']
items = []
for p in pk:
    for r in p['resources']:
        if r.get('url'):
            items.append((p['name'], r))
os.makedirs(out, exist_ok=True)
json.dump(pk, open(os.path.join(out, 'packages.json'), 'w'), ensure_ascii=False)
fails = []
for i, (pname, r) in enumerate(items, 1):
    d = os.path.join(out, pname); os.makedirs(d, exist_ok=True)
    fn = unquote(os.path.basename(urlparse(r['url']).path)) or r['id']
    fn = f"{r['id'][:8]}-{re.sub(r'[^\w.\-]', '_', fn)}"
    path = os.path.join(d, fn)
    exp = r.get('size')
    if os.path.exists(path) and (not exp or os.path.getsize(path) == int(exp)):
        print(i, len(items), 'skip', fn, flush=True); continue
    try:
        req = urllib.request.Request(r['url'].replace('http://', 'https://', 1), headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=60) as resp, open(path + '.part', 'wb') as f:
            shutil.copyfileobj(resp, f, 1 << 20)
        os.replace(path + '.part', path)
        print(i, len(items), 'ok', fn, os.path.getsize(path), flush=True)
    except Exception as e:
        fails.append((r['url'], str(e))); print(i, len(items), 'FAIL', r['url'], e, flush=True)
print('done; failures:', len(fails))
for f in fails: print(f)
