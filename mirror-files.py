"""Mirror the resource files of data.gov.ro datasets (P10b).

Usage:
  python mirror-files.py --catalog data/data.gov.ro/datasets.jsonl --out DIR \
      [--since YYYY-MM-DD] [--formats csv,xls,xlsx,ods] [--max-mb 10] [--sleep 0.5] \
      [--limit N] [--max-requests 6500] [--retry-failed] [--dry-run]

A dataset qualifies when one of its resources has `created` on or after --since.
All its resources in --formats, with a size of --max-mb or less (or unknown), are fetched.
Output: <out>/<resource_id>/<file name> and <out>/manifest.jsonl (one line per attempt).
A resource whose size and last_modified in the catalog did not change since its last attempt is skipped:
after `ok`, always; after a failure (too_large, error, http_error), unless --retry-failed is given.
Standard library only.
"""
import argparse, hashlib, json, os, re, sys, time, urllib.error, urllib.request
from datetime import datetime, timezone
from urllib.parse import urlparse, unquote

UA = 'ckan-explorer/1.0'
TIMEOUT = 60
DEADLINE = 300  # total seconds for one file; a slow trickle must not hang the run
RETRY_WAIT = (2, 5, 15)


class Deadline(Exception):
    pass


def size_of(r):
    try:
        return int(r.get('size'))
    except (TypeError, ValueError):
        return None


def fmt_of(r):
    return (r.get('format') or '').strip().lower().lstrip('.')


def select(catalog, since, formats, max_bytes):
    """Return a list of (package_id, resource) to fetch."""
    out = []
    for line in open(catalog):
        p = json.loads(line)
        res = p.get('resources') or []
        if not any((r.get('created') or '')[:10] >= since for r in res):
            continue
        for r in res:
            s = size_of(r)
            if r.get('url') and fmt_of(r) in formats and (s is None or s <= max_bytes):
                out.append((p['id'], r))
    return out


def upgrade_url(url):
    u = urlparse(url)
    if u.scheme == 'http' and (u.hostname or '').endswith('data.gov.ro'):
        return 'https' + url[4:]
    return url


def file_name(r):
    fn = unquote(os.path.basename(urlparse(r['url']).path))
    fn = re.sub(r'[^\w.\-]', '_', fn).lstrip('.')
    return fn[:150] or r['id']


def load_manifest(path):
    last = {}
    if os.path.exists(path):
        for l in open(path):
            try:
                m = json.loads(l)
            except ValueError:
                continue
            last[m['resource_id']] = m
    return last


def unchanged(m, r, retry_failed=False):
    """True when the last attempt needs no new request: the catalog size and date are the same, and the attempt
    was `ok`, or it failed and --retry-failed is not given (P12d: a weekly refresh must not ask again for 465 known failures)."""
    if not m or m.get('last_modified') != r.get('last_modified') or m.get('size') != r.get('size'):
        return False
    return m['status'] == 'ok' or not retry_failed


def fetch(url, dest, max_bytes, counter):
    """Download to dest via .part. Return a dict of result fields. counter[0] counts requests."""
    rec = dict(status='error', http_status=None, bytes=0, sha256=None, content_type=None, magic=None, error=None)
    for attempt in range(4):
        retry = False
        counter[0] += 1
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                rec['http_status'] = resp.status
                rec['content_type'] = resp.headers.get('Content-Type')
                h = hashlib.sha256(); n = 0; magic = b''; t0 = time.time()
                with open(dest + '.part', 'wb') as f:
                    while True:
                        chunk = resp.read1(1 << 16)  # returns what has arrived, so the deadline check runs often
                        if not chunk:
                            break
                        if time.time() - t0 > DEADLINE:
                            raise Deadline('deadline %ds' % DEADLINE)
                        n += len(chunk)
                        if n > max_bytes:
                            break
                        if len(magic) < 8:
                            magic = (magic + chunk)[:8]
                        h.update(chunk); f.write(chunk)
            if n > max_bytes:
                os.remove(dest + '.part')
                rec.update(status='too_large', bytes=n)
            else:
                os.replace(dest + '.part', dest)
                rec.update(status='ok', bytes=n, sha256=h.hexdigest(), magic=magic.hex(), error=None)
            return rec
        except urllib.error.HTTPError as e:
            rec.update(status='http_error', http_status=e.code, error=str(e))
            retry = e.code == 429 or e.code >= 500
        except Exception as e:
            rec.update(status='error', error=repr(e)[:200])
            retry = not isinstance(e, Deadline)  # a server that trickles past the deadline will do it again
        if os.path.exists(dest + '.part'):
            os.remove(dest + '.part')
        if not retry or attempt == 3:
            return rec
        time.sleep(RETRY_WAIT[attempt])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--catalog', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--since', default='2025-01-01')
    ap.add_argument('--formats', default='csv,xls,xlsx,ods')
    ap.add_argument('--max-mb', type=float, default=10)
    ap.add_argument('--sleep', type=float, default=0.5)
    ap.add_argument('--limit', type=int)
    ap.add_argument('--max-requests', type=int, default=6500)
    ap.add_argument('--retry-failed', action='store_true', help='also request files whose last attempt failed and whose catalog entry did not change')
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args(argv)
    max_bytes = int(a.max_mb * 1024 * 1024)
    items = select(a.catalog, a.since, set(a.formats.lower().split(',')), max_bytes)
    if a.dry_run:
        last = load_manifest(os.path.join(a.out, 'manifest.jsonl'))
        print('files:', len(items), 'known bytes:', sum(size_of(r) or 0 for _, r in items),
              'unknown size:', sum(1 for _, r in items if size_of(r) is None),
              'to fetch:', sum(1 for _, r in items if not unchanged(last.get(r['id']), r, a.retry_failed)))
        return 0
    parent = os.path.dirname(os.path.abspath(a.out))
    if not os.path.isdir(parent):
        sys.exit('parent of --out does not exist (disk not mounted?): ' + parent)
    os.makedirs(a.out, exist_ok=True)
    mpath = os.path.join(a.out, 'manifest.jsonl')
    last = load_manifest(mpath)
    mf = open(mpath, 'a')
    counter = [0]; attempts = 0; bad = 0; skipped = 0
    for i, (pid, r) in enumerate(items, 1):
        if a.limit is not None and attempts >= a.limit:
            break
        if unchanged(last.get(r['id']), r, a.retry_failed):
            skipped += 1
            continue
        if counter[0] >= a.max_requests:
            print('request cap reached'); break
        d = os.path.join(a.out, r['id']); os.makedirs(d, exist_ok=True)
        url = upgrade_url(r['url'])
        res = fetch(url, os.path.join(d, file_name(r)), max_bytes, counter)
        rec = dict(resource_id=r['id'], package_id=pid, url=r['url'], status=res['status'],
                   http_status=res['http_status'], bytes=res['bytes'], sha256=res['sha256'],
                   content_type=res['content_type'], magic=res['magic'], error=res['error'],
                   fetched=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                   last_modified=r.get('last_modified'), size=r.get('size'))
        mf.write(json.dumps(rec) + '\n'); mf.flush()
        attempts += 1
        if res['status'] != 'ok':
            bad += 1
        print(i, len(items), rec['status'], rec['http_status'], rec['bytes'], rec['error'] or '', flush=True)
        if attempts == 200 and bad > 40:
            sys.exit('fail fast: more than 20% of the first 200 attempts failed')
        time.sleep(a.sleep)
    print('attempts:', attempts, 'skipped:', skipped, 'requests:', counter[0])
    return 0


if __name__ == '__main__':
    sys.exit(main())
