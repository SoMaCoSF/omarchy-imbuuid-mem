#!/usr/bin/env python3
# Tests for the provops verbs (SOM-DOC-11037): pull / replay /
# audit / validate over a seeded fixture store — exact-set
# pulls by provenance fields, replay of a decision+action
# receipt chain (and a tampered chain), audit catching planted
# corruption, validate refusing malformed bodies, and every
# op's self-receipt. VM-side and headless.
#
# Run: python3 -m unittest discover -s tests -v

import hashlib
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
BIN = os.path.join(PLUGIN, "bin")

_loader = importlib.machinery.SourceFileLoader(
    "memlib", os.path.join(BIN, "memlib.py"))
_spec = importlib.util.spec_from_loader("memlib", _loader)
memlib = importlib.util.module_from_spec(_spec)
_loader.exec_module(memlib)


def rid(n):
    return "00000000-0000-8000-8000-%012d" % n


def decision_cache_key(dec):
    """The 11029 derivation, written out here so the test does
    not borrow the implementation it checks: sha256 over the
    class, the sorted option id=description pairs, the context
    digest, and the backend id."""
    pairs = sorted("%s=%s" % (o["id"], o.get("description", ""))
                   for o in dec["options"])
    material = "\n".join([dec["class"]] + pairs
                         + [dec["contextDigest"], dec["backend"]])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def args_digest(args):
    return hashlib.sha256(json.dumps(
        args, sort_keys=True, ensure_ascii=False,
        separators=(",", ":")).encode("utf-8")).hexdigest()


class ProvopCase(unittest.TestCase):
    """A seeded fixture store: forma + ryd surfaces, a
    supersede pair, and a decision+action receipt chain."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.mem_dir = os.path.join(self.tmp.name, "imbuuid-mem")
        os.makedirs(self.mem_dir)
        self._env = mock.patch.dict(
            os.environ, {"IMBUUID_MEM_STATE_DIR": self.mem_dir})
        self._env.start()
        self.conn = memlib.open_db()
        add = memlib.add_record
        # forma surface: three records, one superseded.
        self.f_old = add(self.conn, kind="conversation", source="forma",
                         summary="forma eval: cube v1",
                         body={"surface": "forma", "thread": "th-forma"},
                         record_id=rid(1), ts="2026-12-02T09:00:00-08:00")
        self.f_new = add(self.conn, kind="conversation", source="forma",
                         summary="forma eval: cube v2",
                         body={"surface": "forma", "thread": "th-forma"},
                         record_id=rid(2), ts="2026-12-02T09:05:00-08:00",
                         supersedes=rid(1))
        self.f3 = add(self.conn, kind="conversation", source="forma",
                      summary="forma render: cube",
                      body={"surface": "forma", "thread": "th-forma"},
                      record_id=rid(3), ts="2026-12-02T09:10:00-08:00")
        # ryd surface: two records on another thread.
        self.r1 = add(self.conn, kind="conversation", source="ryd",
                      summary="ryd ask: counts only",
                      body={"surface": "ryd", "thread": "th-ryd"},
                      record_id=rid(4), ts="2026-12-02T09:20:00-08:00")
        self.r2 = add(self.conn, kind="note", source="ryd",
                      summary="ryd note",
                      body={"surface": "ryd", "thread": "th-ryd"},
                      record_id=rid(5), ts="2026-12-02T09:25:00-08:00")
        # The decision + action receipt chain (11029 / 11030).
        dec = {"class": "action-map",
               "options": [{"id": "run", "description": "run the verb"},
                           {"id": "none", "description": "prose only"}],
               "choice": "run", "confidence": 0.9,
               "distribution": {"run": 0.9, "none": 0.1},
               "backend": "jevie-wrap@jev-1.13.0",
               "contextDigest": "ctx-abc"}
        dec["cacheKey"] = decision_cache_key(dec)
        self.dec = dec
        self.d1 = add(self.conn, kind="note", source="ryd",
                      summary="decision action-map → run",
                      body={"surface": "ryd", "thread": "th-dec",
                            "decision": dec},
                      record_id=rid(6), ts="2026-12-02T09:30:00-08:00")
        act_args = {"cmd": "ryd.py roster --counts"}
        self.a1 = add(self.conn, kind="note", source="ryd",
                      summary="action ryd-chat run",
                      body={"surface": "ryd", "thread": "th-dec",
                            "action": {"verb": "ryd-chat run",
                                       "args": act_args,
                                       "argsDigest": args_digest(act_args),
                                       "gate": "human-tap", "exit": 0,
                                       "ranFor": rid(6)}},
                      record_id=rid(7), ts="2026-12-02T09:31:00-08:00")

    def tearDown(self):
        self.conn.close()
        self._env.stop()
        self.tmp.cleanup()

    def sql(self, statement, params=()):
        """Direct SQL — the fixture's way to plant corruption the
        API layer would never write."""
        raw = memlib.sqlite3.connect(memlib.db_path())
        raw.execute("PRAGMA foreign_keys = OFF")
        raw.execute(statement, params)
        raw.commit()
        raw.close()

    def receipts(self, op):
        rows = self.conn.execute(
            "SELECT body FROM records WHERE kind = 'panel'").fetchall()
        out = []
        for row in rows:
            body = json.loads(row[0])
            if body.get("provop", {}).get("op") == op:
                out.append(body["provop"])
        return out


class TestPull(ProvopCase):

    def test_surface_pull_is_exact(self):
        result = memlib.prov_pull(self.conn, {"surface": "forma"})
        self.assertEqual(result["set"]["count"], 3)
        got = {r["id"] for r in result["records"]}
        self.assertEqual(got, {rid(1), rid(2), rid(3)})
        self.assertEqual(result["ports"]["superseded"], 1)
        self.assertEqual(result["ports"]["kept"], 2)
        self.assertTrue(result["conservation"]["balanced"])
        # The digest names exactly this set: recompute it from
        # the records themselves, independently of the impl's
        # helper composition.
        digests = []
        for rec in result["records"]:
            clean = {k: v for k, v in rec.items() if k != "port"}
            digests.append(hashlib.sha256(json.dumps(
                clean, sort_keys=True, ensure_ascii=False,
                separators=(",", ":")).encode("utf-8")).hexdigest())
        expect = hashlib.sha256(
            "\n".join(sorted(digests)).encode("utf-8")).hexdigest()
        self.assertEqual(result["set"]["digest"], expect)

    def test_pull_by_kind_and_thread(self):
        result = memlib.prov_pull(
            self.conn, {"kind": "note", "thread": "th-dec"})
        self.assertEqual({r["id"] for r in result["records"]},
                         {rid(6), rid(7)})

    def test_window_decays_outside_records(self):
        result = memlib.prov_pull(
            self.conn, {"surface": "forma"},
            since_text="2026-12-02T09:04:00-08:00")
        self.assertEqual(result["set"]["count"], 3)
        self.assertEqual(result["ports"]["decayed"], 1)  # rid(1), 09:00
        self.assertEqual(result["ports"]["superseded"], 0)

    def test_pull_receipts_itself_and_excludes_itself(self):
        before = memlib.stats(self.conn)["records"]
        result = memlib.prov_pull(self.conn, {"surface": "ryd"})
        self.assertEqual(result["watermark"]["records"], before)
        # surface=ryd names four records: the two ryd-thread
        # records plus the decision chain, which also lives on
        # the ryd surface.
        self.assertEqual(result["set"]["count"], 4)
        self.assertEqual({r["id"] for r in result["records"]},
                         {rid(4), rid(5), rid(6), rid(7)})
        receipts = self.receipts("pull")
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0]["setCount"], 4)
        self.assertEqual(receipts[0]["setDigest"],
                         result["set"]["digest"])
        self.assertEqual(memlib.stats(self.conn)["records"], before + 1)


class TestReplay(ProvopCase):

    def test_chain_rederives_coherent(self):
        result = memlib.prov_replay(self.conn, {"thread": "th-dec"})
        self.assertEqual(result["ports"]["blocked"], 0)
        self.assertGreaterEqual(result["verified"], 2)
        self.assertIn("coherent", result["verdict"])
        self.assertIn("does not", result["limit"])
        joined = "\n".join(result["lines"])
        self.assertIn("cache key re-derived", joined)
        self.assertIn("args digest re-derived", joined)
        self.assertEqual(len(self.receipts("replay")), 1)

    def test_tampered_cache_key_blocks(self):
        body = json.loads(self.conn.execute(
            "SELECT body FROM records WHERE id = ?",
            (rid(6),)).fetchone()[0])
        body["decision"]["cacheKey"] = "0" * 64
        self.sql("UPDATE records SET body = ? WHERE id = ?",
                 (json.dumps(body), rid(6)))
        result = memlib.prov_replay(self.conn, {"thread": "th-dec"})
        self.assertEqual(result["ports"]["blocked"], 1)
        self.assertIn("incoherent", result["verdict"])
        self.assertIn("cacheKey", "\n".join(result["lines"]))

    def test_replay_requires_a_thread(self):
        with self.assertRaises(memlib.MemError):
            memlib.prov_replay(self.conn, {"surface": "ryd"})


class TestAudit(ProvopCase):

    def test_clean_store_holds(self):
        result = memlib.prov_audit(self.conn)
        self.assertEqual(result["verdict"], "integrity holds")
        self.assertEqual(result["findings"], 0)
        self.assertEqual(result["ports"]["blocked"], 0)
        receipts = self.receipts("audit")
        self.assertEqual(len(receipts), 1)
        self.assertIn(rid(1), receipts[0]["historyIds"])

    def test_planted_corruption_is_named(self):
        # Dangling supersedes (target not in the store).
        self.sql("INSERT INTO records (id, kind, ts, source,"
                 " summary, body, supersedes) VALUES (?, 'note',"
                 " '2026-12-02T10:00:00-08:00', 'plant', 'dangling',"
                 " '{}', ?)", (rid(101), rid(999)))
        # Unregistered kind.
        self.sql("INSERT INTO records (id, kind, ts, source,"
                 " summary, body, supersedes) VALUES (?, 'ghost',"
                 " '2026-12-02T10:01:00-08:00', 'plant', 'ghost kind',"
                 " '{}', NULL)", (rid(102),))
        # A supersedes cycle.
        self.sql("INSERT INTO records (id, kind, ts, source,"
                 " summary, body, supersedes) VALUES (?, 'note',"
                 " '2026-12-02T10:02:00-08:00', 'plant', 'cycle a',"
                 " '{}', ?)", (rid(103), rid(104)))
        self.sql("INSERT INTO records (id, kind, ts, source,"
                 " summary, body, supersedes) VALUES (?, 'note',"
                 " '2026-12-02T10:03:00-08:00', 'plant', 'cycle b',"
                 " '{}', ?)", (rid(104), rid(103)))
        result = memlib.prov_audit(self.conn)
        self.assertGreaterEqual(result["ports"]["blocked"], 3)
        joined = "\n".join(result["lines"])
        self.assertIn("dangling", joined)
        self.assertIn("not in the registry", joined)
        self.assertIn("cycle", joined)
        self.assertIn("integrity findings", result["verdict"])

    def test_history_loss_is_named(self):
        memlib.prov_audit(self.conn)  # first audit receipts the ids
        self.sql("DELETE FROM records WHERE id = ?", (rid(3),))
        result = memlib.prov_audit(self.conn)
        joined = "\n".join(result["lines"])
        self.assertIn("history loss", joined)
        self.assertIn(rid(3), joined)


class TestValidate(ProvopCase):

    def test_decision_record_conforms(self):
        result = memlib.prov_validate(self.conn, {"id": rid(6)})
        self.assertEqual(result["verdict"],
                         "all 1 record(s) conform")
        self.assertEqual(result["results"][0]["failures"], [])
        self.assertEqual(len(self.receipts("validate")), 1)

    def test_malformed_decision_fails_with_fields_named(self):
        memlib.add_record(self.conn, kind="note", source="test",
                          summary="bad decision",
                          body={"decision": {"class": "x"}},
                          record_id=rid(50),
                          ts="2026-12-02T10:10:00-08:00")
        result = memlib.prov_validate(self.conn, {"id": rid(50)})
        self.assertEqual(result["ports"]["blocked"], 1)
        failures = result["results"][0]["failures"]
        joined = "; ".join(failures)
        self.assertIn("body.decision.options", joined)
        self.assertIn("body.decision.backend", joined)

    def test_non_object_body_fails_the_envelope(self):
        self.sql("INSERT INTO records (id, kind, ts, source,"
                 " summary, body, supersedes) VALUES (?, 'note',"
                 " '2026-12-02T10:11:00-08:00', 'plant', 'list body',"
                 " '[1, 2]', NULL)", (rid(51),))
        result = memlib.prov_validate(self.conn, {"id": rid(51)})
        self.assertEqual(result["ports"]["blocked"], 1)
        self.assertIn("body: not a JSON object",
                      "; ".join(result["results"][0]["failures"]))


class ProvopScriptCase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.mem_dir = os.path.join(self.tmp.name, "imbuuid-mem")
        os.makedirs(self.mem_dir)
        self.env = dict(os.environ,
                        IMBUUID_MEM_STATE_DIR=self.mem_dir)

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self, name, *args):
        return subprocess.run([sys.executable,
                               os.path.join(BIN, name), *args],
                              capture_output=True, text=True,
                              env=self.env)

    def test_pull_and_replay_via_scripts(self):
        self.run_script("mem-add", "--kind", "note", "--source", "t",
                        "--summary", "forma thing",
                        "--body", '{"surface": "forma"}')
        out = self.run_script("mem-pull", "surface=forma")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        result = json.loads(out.stdout)
        self.assertEqual(result["op"], "pull")
        self.assertEqual(result["set"]["count"], 1)
        out = self.run_script("mem-replay")
        self.assertEqual(out.returncode, 1)
        self.assertIn("thread", json.loads(out.stdout)["error"])
        out = self.run_script("mem-audit")
        self.assertEqual(json.loads(out.stdout)["verdict"],
                         "integrity holds")


if __name__ == "__main__":
    unittest.main()
