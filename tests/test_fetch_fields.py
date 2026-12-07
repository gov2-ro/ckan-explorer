"""Tests for fetch-fields.py (no network). Run: python3 -m unittest discover tests"""
import importlib.util
import json
import os
import re
import shutil
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("ff", os.path.join(HERE, "..", "fetch-fields.py"))
ff = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ff)


def uid(n):
    return "00000000-0000-0000-0000-%012d" % n


class FakePortal:
    """tables: id -> list of row dicts. A missing id does not exist. sql=False: endpoint answers 403."""

    def __init__(self, tables, sql=True):
        self.tables, self.sql, self.calls = tables, sql, []

    def __call__(self, url, body=None, timeout=120):
        self.calls.append((url, body))
        if "datastore_search_sql" in url:
            if not self.sql:
                return 403, json.dumps({"success": False, "error": {"__type": "Authorization Error"}})
            ids = re.findall(r"SELECT '([^']*)' AS r", body["sql"])
            for i in ids:
                if i not in self.tables:
                    return 400, json.dumps({"success": False, "error": {"info": 'relation "%s" does not exist' % i}})
            recs = []
            for i in ids:
                rows = self.tables[i][:3]
                recs.append({"r": i, "n": len(self.tables[i]), "s": json.dumps(rows) if rows else None})
            return 200, json.dumps({"success": True, "result": {"records": recs}})
        rid = re.search(r"resource_id=([^&]+)", url).group(1)
        if rid not in self.tables:
            return 404, json.dumps({"success": False, "error": {"__type": "Not Found Error"}})
        rows = self.tables[rid][:3]
        names = list(rows[0]) if rows else ["_id", "a"]
        fields = [{"id": n, "type": "text"} for n in names]
        return 200, json.dumps({"success": True, "result": {"fields": fields, "total": len(self.tables[rid]), "records": rows}})


def row(i=1, **kw):
    return {"_id": i, "a": "x", "b": "y", "_full_text": "'x'", **kw}


class FetchFieldsTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(ff.time, "sleep")
        p.start()
        self.addCleanup(p.stop)

    def go(self, portal, ids, batch=50, per_resource=False):
        todo = [(i, "pkg") for i in ids]
        fx = ff.Fetcher("https://x.example", sleep=0)
        out = []
        with mock.patch.object(ff, "request", portal):
            ff.run(fx, todo, out.append, batch, per_resource)
        return fx, {r["resource_id"]: r for r in out}

    def test_uuid_guard_sends_bad_id_to_method_b(self):
        bad = 'x"; DROP TABLE y; --'
        portal = FakePortal({uid(1): [row()], bad: [row()]})
        fx, out = self.go(portal, [uid(1), bad])
        sqls = [b["sql"] for u, b in portal.calls if b]
        self.assertTrue(all("DROP" not in s for s in sqls))
        self.assertEqual(out[bad]["method"], "search")
        self.assertEqual(out[uid(1)]["method"], "sql")

    def test_sql_batch_parses_fields_total_sample(self):
        portal = FakePortal({uid(1): [row(1), row(2), row(3), row(4)]})
        fx, out = self.go(portal, [uid(1)])
        r = out[uid(1)]
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["total"], 4)
        self.assertEqual(r["fields"], [{"id": "a"}, {"id": "b"}])
        self.assertEqual(r["sample"], [["x", "y"]] * 3)

    def test_full_text_and_id_left_out(self):
        portal = FakePortal({uid(1): [row()], uid(2): [row()]})
        for per in (False, True):
            _, out = self.go(portal, [uid(1), uid(2)], per_resource=per)
            for r in out.values():
                self.assertNotIn("_id", [f["id"] for f in r["fields"]])
                self.assertNotIn("_full_text", [f["id"] for f in r["fields"]])

    def test_batch_failure_bisects_to_single_not_found(self):
        ids = [uid(i) for i in range(1, 6)]
        portal = FakePortal({i: [row()] for i in ids if i != uid(3)})
        fx, out = self.go(portal, ids)
        self.assertEqual(out[uid(3)]["status"], "not_found")
        self.assertEqual([out[i]["status"] for i in ids if i != uid(3)], ["ok"] * 4)
        self.assertTrue(all(out[i]["method"] == "sql" for i in ids if i != uid(3)))

    def test_named_missing_table_dropped_without_bisect(self):
        ids = [uid(i) for i in range(1, 9)]
        portal = FakePortal({i: [row()] for i in ids if i != uid(3)})
        fx, out = self.go(portal, ids)
        self.assertEqual(out[uid(3)]["status"], "not_found")
        self.assertEqual(sum(r["status"] == "ok" for r in out.values()), 7)
        self.assertEqual(fx.requests, 2)

    def test_empty_table_falls_back_to_method_b(self):
        portal = FakePortal({uid(1): [], uid(2): [row()]})
        fx, out = self.go(portal, [uid(1), uid(2)])
        self.assertEqual(out[uid(1)]["method"], "search")
        self.assertEqual(out[uid(1)]["total"], 0)
        self.assertEqual(out[uid(1)]["fields"], [{"id": "a", "type": "text"}])
        self.assertEqual(out[uid(2)]["method"], "sql")

    def test_no_sql_endpoint_uses_method_b(self):
        portal = FakePortal({uid(1): [row()], uid(2): [row()]}, sql=False)
        fx, out = self.go(portal, [uid(1), uid(2)])
        self.assertTrue(all(r["method"] == "search" and r["status"] == "ok" for r in out.values()))
        self.assertEqual(sum(1 for u, b in portal.calls if "datastore_search_sql" in u), 1)

    def test_resume_skips_ok_refetches_error(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        with open(os.path.join(tmp, "datasets.jsonl"), "w") as f:
            f.write(json.dumps({"id": "pkg", "resources": [
                {"id": uid(1), "datastore_active": True},
                {"id": uid(2), "datastore_active": True},
                {"id": uid(3), "datastore_active": False}]}) + "\n")
        with open(os.path.join(tmp, "fields.jsonl"), "w") as f:
            f.write(json.dumps({"resource_id": uid(1), "package_id": "pkg", "status": "ok", "method": "sql",
                                "fields": [], "total": 1, "sample": []}) + "\n")
            f.write(json.dumps({"resource_id": uid(2), "package_id": "pkg", "status": "error", "error": "boom"}) + "\n")
        portal = FakePortal({uid(1): [row()], uid(2): [row()]})
        with mock.patch.object(ff, "request", portal):
            ff.main(["https://x.example", "--data", tmp, "--sleep", "0"])
        sqls = [b["sql"] for u, b in portal.calls if b]
        self.assertEqual(len(sqls), 1)
        self.assertIn(uid(2), sqls[0])
        self.assertNotIn(uid(1), sqls[0])
        lines = [json.loads(l) for l in open(os.path.join(tmp, "fields.jsonl"))]
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[-1]["status"], "ok")

    def test_sample_values_cut_to_200_chars(self):
        portal = FakePortal({uid(1): [row(a="z" * 500)]})
        _, out = self.go(portal, [uid(1)])
        self.assertEqual(len(out[uid(1)]["sample"][0][0]), 200)
        _, out = self.go(portal, [uid(1)], per_resource=True)
        self.assertEqual(len(out[uid(1)]["sample"][0][0]), 200)


if __name__ == "__main__":
    unittest.main()
