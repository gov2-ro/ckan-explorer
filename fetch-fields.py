#!/usr/bin/env python3
"""Fetch the DataStore fields, row count and first rows of each resource (spec: docs/specs/P8-fetch-fields.md).

Usage: python fetch-fields.py <ckan_instance_url> [--data DIR] [--batch N] [--sleep SECONDS]
                              [--limit N] [--per-resource]

Input: <DIR>/datasets.jsonl (default DIR: data/<hostname>/). Output: <DIR>/fields.jsonl (append, resumable).
Method A: batched datastore_search_sql (POST). Method B: datastore_search, one request per resource.
Standard library only.
"""
import argparse, json, os, re, sys, time, urllib.request, urllib.error
from collections import Counter
from urllib.parse import urlparse, urlencode

UA = "ckan-explorer/1.0"
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
SKIP_COLS = ("_id", "_full_text")
SAMPLE_ROWS = 3
VALUE_MAX = 200
FINAL = ("ok", "not_found", "forbidden")
TRIES = 4


class Stop(Exception):
    pass


def request(url, body=None, timeout=120):
    """One HTTP attempt. Returns (http_status, text). Raises on network failure."""
    data = json.dumps(body).encode() if body is not None else None
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def cut(v):
    return v[:VALUE_MAX] if isinstance(v, str) else v


def sample_rows(rows, names):
    return [[cut(r.get(n)) for n in names] for r in rows[:SAMPLE_ROWS]]


class Fetcher:
    def __init__(self, base, sleep=1.0, limit=None):
        self.base = base.rstrip("/")
        self.sleep, self.limit = sleep, limit
        self.requests = 0
        self.max_bytes = 0
        self.sql_ok = False       # a SQL request succeeded
        self.sql_off = False      # SQL endpoint unusable
        self.successes = 0
        self.errors = 0
        self.checked = False

    def call(self, path, body=None):
        """HTTP with retry. Returns (status, text); status 0 means network failure after retries."""
        status, text = 0, ""
        for i in range(TRIES):
            if self.limit is not None and self.requests >= self.limit:
                raise Stop("request limit reached")
            if self.requests:
                time.sleep(self.sleep)
            self.requests += 1
            try:
                status, text = request(self.base + path, body)
            except Exception as e:  # network error
                status, text = 0, str(e)
            self.max_bytes = max(self.max_bytes, len(text.encode("utf-8")))
            if status and status != 429 and status < 500:
                return status, text
            if i < TRIES - 1:
                time.sleep(2 ** i)
        return status, text

    # --- method A
    def sql_batch(self, ids):
        """Returns (rows, None) with rows {id: (total, sample_text_or_None)}, or (None, (status, text))."""
        parts = ['SELECT \'%s\' AS r, (SELECT count(*) FROM "%s") AS n, '
                 '(SELECT json_agg(t)::text FROM (SELECT * FROM "%s" ORDER BY _id LIMIT %d) t) AS s'
                 % (i, i, i, SAMPLE_ROWS) for i in ids]
        status, text = self.call("/api/3/action/datastore_search_sql", {"sql": " UNION ALL ".join(parts)})
        try:
            j = json.loads(text)
        except ValueError:
            j = None
        if status == 200 and isinstance(j, dict) and j.get("success"):
            self.sql_ok = True
            return {r["r"]: (int(r["n"]), r["s"]) for r in j["result"]["records"]}, None
        return None, (status, text)

    def record_a(self, rid, pid, total, s):
        rows = json.loads(s)
        names = [k for k in rows[0] if k not in SKIP_COLS]
        return {"resource_id": rid, "package_id": pid, "status": "ok", "method": "sql",
                "fields": [{"id": n} for n in names], "total": total, "sample": sample_rows(rows, names)}

    # --- method B
    def search(self, rid, pid):
        status, text = self.call("/api/3/action/datastore_search?" + urlencode({"resource_id": rid, "limit": SAMPLE_ROWS}))
        base = {"resource_id": rid, "package_id": pid}
        try:
            j = json.loads(text)
        except ValueError:
            j = None
        if status == 200 and isinstance(j, dict) and j.get("success"):
            res = j["result"]
            fields = [f for f in res["fields"] if f["id"] not in SKIP_COLS]
            names = [f["id"] for f in fields]
            return {**base, "status": "ok", "method": "search", "fields": fields,
                    "total": res.get("total", 0), "sample": sample_rows(res.get("records", []), names)}
        return {**base, **failure(status, text), "method": "search"}


def failure(status, text):
    if status == 404 or "does not exist" in text or "Not found" in text:
        return {"status": "not_found"}
    if status in (401, 403):
        return {"status": "forbidden"}
    return {"status": "error", "error": ("HTTP %s: %s" % (status, text[:300])) if status else text[:300]}


def load_resources(path):
    seen, out = set(), []
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            p = json.loads(line)
            for r in p.get("resources", []):
                if r.get("datastore_active") and r.get("id") not in seen:
                    seen.add(r["id"])
                    out.append((r["id"], p.get("id")))
    return out


def load_done(path):
    done = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rec = json.loads(line)
                    done[rec["resource_id"]] = rec
    return done


def run(fx, todo, emit, batch=50, per_resource=False):
    """todo: list of (rid, pid). emit(record) is called for each finished resource."""
    pids = dict(todo)

    def done(rec):
        if rec["status"] == "ok":
            fx.successes += 1
        elif rec["status"] == "error":
            fx.errors += 1
        emit(rec)
        if fx.requests >= 20 and not fx.checked:
            fx.checked = True
            if fx.successes == 0 and fx.errors > 0:
                raise Stop("first %d requests failed: %s" % (fx.requests, rec.get("error")))

    def method_b(rid):
        done(fx.search(rid, pids[rid]))

    def method_a(ids):
        if fx.sql_off:
            for i in ids:
                method_b(i)
            return
        rows, err = fx.sql_batch(ids)
        if rows is not None:
            for i in ids:
                got = rows.get(i)
                if got is None or got[1] is None or got[0] == 0:
                    method_b(i)   # empty table or missing row
                else:
                    done(fx.record_a(i, pids[i], got[0], got[1]))
            return
        status, text = err
        low = text.lower()
        if not fx.sql_ok and (status in (403, 404) or "not authorized" in low) and "does not exist" not in low:
            fx.sql_off = True
            for i in ids:
                method_b(i)
            return
        named = [i for i in ids if re.search(r'relation \\*"%s\\*" does not exist' % re.escape(i), text)]
        if named:
            for i in named:
                done({"resource_id": i, "package_id": pids[i], "status": "not_found", "method": "sql"})
            rest = [i for i in ids if i not in named]
            if rest:
                method_a(rest)
            return
        if len(ids) == 1:
            done({"resource_id": ids[0], "package_id": pids[ids[0]], **failure(status, text), "method": "sql"})
            return
        mid = len(ids) // 2
        method_a(ids[:mid])
        method_a(ids[mid:])

    ids_all = [r for r, _ in todo]
    if per_resource:
        for rid in ids_all:
            method_b(rid)
        return
    sqlable = [i for i in ids_all if UUID.match(i)]
    for rid in ids_all:
        if not UUID.match(rid):
            method_b(rid)
    for k in range(0, len(sqlable), batch):
        method_a(sqlable[k:k + batch])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("url")
    ap.add_argument("--data")
    ap.add_argument("--batch", type=int, default=50)
    ap.add_argument("--sleep", type=float, default=1.0)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--per-resource", action="store_true")
    a = ap.parse_args(argv)
    d = a.data or os.path.join("data", urlparse(a.url).hostname)
    out_path = os.path.join(d, "fields.jsonl")
    resources = load_resources(os.path.join(d, "datasets.jsonl"))
    prior = load_done(out_path)
    todo = [(r, p) for r, p in resources if prior.get(r, {}).get("status") not in FINAL]
    skipped = len(resources) - len(todo)
    fx = Fetcher(a.url, a.sleep, a.limit)
    t0 = time.time()
    counts = Counter()
    reason = None
    with open(out_path, "a", encoding="utf-8") as f:
        def emit(rec):
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            counts[(rec["status"], rec.get("method"))] += 1
        try:
            run(fx, todo, emit, a.batch, a.per_resource)
        except Stop as e:
            reason = str(e)
    print("resources that qualify: %d" % len(resources))
    print("already done: %d" % skipped)
    print("fetched now: %d" % sum(counts.values()))
    print("requests sent: %d; largest response: %d bytes; time: %.0f s" % (fx.requests, fx.max_bytes, time.time() - t0))
    for (st, m), n in sorted(counts.items(), key=str):
        print("  status=%s method=%s: %d" % (st, m, n))
    if reason:
        print("stopped: " + reason, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
