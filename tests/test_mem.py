#!/usr/bin/env python3
# Tests for somacomarchy.imbuuid-mem's logic: the append-only
# store (bin/memlib.py), the kind registry, deterministic search,
# bounded context blocks, the mem.jsonl import, the export, and
# the bin/ scripts as subprocesses. VM-side and headless. QML
# device rendering is not covered here and is graded UNVERIFIED
# in BUILD.md.
#
# Run: python3 -m unittest discover -s tests -v

import contextlib
import importlib.machinery
import importlib.util
import io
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


class EnvCase(unittest.TestCase):
    """Base: an isolated mem state dir (and tessera dir for the
    import default path)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.mem_dir = os.path.join(self.tmp.name, "imbuuid-mem")
        self.tess_dir = os.path.join(self.tmp.name, "tessera")
        os.makedirs(self.mem_dir)
        os.makedirs(self.tess_dir)
        env = {"IMBUUID_MEM_STATE_DIR": self.mem_dir,
               "TESSERA_STATE_DIR": self.tess_dir}
        self._env = mock.patch.dict(os.environ, env)
        self._env.start()
        self.conn = memlib.open_db()

    def tearDown(self):
        self.conn.close()
        self._env.stop()
        self.tmp.cleanup()

    def add(self, summary, kind="note", source="test",
            body=None, **kw):
        return memlib.add_record(self.conn, kind=kind, source=source,
                                 summary=summary, body=body or {}, **kw)


class TestStoreBasics(EnvCase):

    def test_db_created_on_first_open_with_seeded_registry(self):
        self.assertTrue(os.path.isfile(
            os.path.join(self.mem_dir, "mem.db")))
        names = [k["name"] for k in memlib.list_kinds(self.conn)]
        self.assertEqual(names, ["conversation", "note", "panel",
                                 "spawn", "trace"])

    def test_add_round_trip_and_provisional_id_shape(self):
        rec = self.add("first memory", body={"k": "v"})
        self.assertEqual(rec["summary"], "first memory")
        self.assertEqual(rec["body"], {"k": "v"})
        self.assertEqual(rec["idStatus"], "PROVISIONAL")
        # IMBUUID posture: version nibble 8, variant 8/9/a/b.
        self.assertEqual(rec["id"][14], "8")
        self.assertIn(rec["id"][19], "89ab")
        self.assertIsNone(rec["supersedes"])
        self.assertEqual(memlib.get_record(self.conn, rec["id"]), rec)

    def test_add_requires_kind_source_summary(self):
        for kw in ({"kind": ""}, {"source": ""}, {"summary": ""}):
            base = {"kind": "note", "source": "test", "summary": "x"}
            base.update(kw)
            with self.assertRaises(memlib.MemError):
                memlib.add_record(self.conn, body={}, **base)


class TestAppendOnly(EnvCase):

    def test_no_update_or_delete_verbs_exist(self):
        for name in ("update_record", "delete_record", "remove_record",
                     "edit_record", "purge"):
            self.assertFalse(hasattr(memlib, name), name)

    def test_duplicate_id_refused(self):
        rec = self.add("one")
        with self.assertRaises(memlib.MemError):
            memlib.add_record(self.conn, kind="note", source="test",
                              summary="again", record_id=rec["id"])

    def test_unknown_kind_refused_and_names_the_route(self):
        with self.assertRaises(memlib.MemError) as ctx:
            self.add("x", kind="telemetry")
        self.assertIn("mem-kind add", str(ctx.exception))

    def test_supersedes_target_must_exist(self):
        with self.assertRaises(memlib.MemError):
            self.add("x", supersedes="559efef5-d8cd-8000-8200-0341203e5c3f")


class TestSupersede(EnvCase):

    def test_chain_marks_tail_and_stats(self):
        old = self.add("the hall has 480 racks")
        new = self.add("the hall has 512 racks", supersedes=old["id"])
        rows = memlib.tail(self.conn, n=10)
        by_id = {r["id"]: r for r in rows}
        self.assertTrue(by_id[old["id"]]["superseded"])
        self.assertFalse(by_id[new["id"]]["superseded"])
        info = memlib.stats(self.conn)
        self.assertEqual(info["records"], 2)
        self.assertEqual(info["superseded"], 1)
        self.assertEqual(info["live"], 1)

    def test_search_excludes_superseded_by_default(self):
        old = self.add("quux capacity is 10 units")
        self.add("quux capacity is 12 units", supersedes=old["id"])
        hits = memlib.search(self.conn, "quux capacity")
        self.assertEqual([h["id"] for h in hits], [hits[0]["id"]])
        self.assertNotEqual(hits[0]["id"], old["id"])
        both = memlib.search(self.conn, "quux capacity",
                             include_superseded=True)
        self.assertEqual(len(both), 2)


class TestKindRegistry(EnvCase):

    def test_add_kind_then_write_without_migration(self):
        memlib.add_kind(self.conn, "telemetry", "Sensor readings")
        rec = self.add("cpu at 62C", kind="telemetry")
        self.assertEqual(rec["kind"], "telemetry")
        kinds = {k["name"]: k for k in memlib.list_kinds(self.conn)}
        self.assertEqual(kinds["telemetry"]["count"], 1)
        self.assertEqual(kinds["telemetry"]["description"],
                         "Sensor readings")

    def test_duplicate_and_bad_slug_refused(self):
        with self.assertRaises(memlib.MemError):
            memlib.add_kind(self.conn, "note")
        for bad in ("Has Space", "9lives", "", "under_score"):
            with self.assertRaises(memlib.MemError):
                memlib.add_kind(self.conn, bad)


class TestSearch(EnvCase):

    def test_ranking_strong_match_beats_weak(self):
        self.add("coolant loop pressure nominal",
                 body={"detail": "coolant coolant coolant loop"})
        self.add("a note that mentions coolant once", body={})
        self.add("completely unrelated entry", body={"x": "y"})
        hits = memlib.search(self.conn, "coolant loop")
        self.assertEqual(len(hits), 2)
        self.assertIn("pressure nominal", hits[0]["summary"])
        self.assertGreater(hits[0]["score"], hits[1]["score"])

    def test_body_text_is_searchable(self):
        self.add("weekly reading", body={"sensor": "brontide-7"})
        hits = memlib.search(self.conn, "brontide")
        self.assertEqual(len(hits), 1)

    def test_no_match_returns_empty(self):
        self.add("something stored")
        self.assertEqual(memlib.search(self.conn, "zzqq nonexistent"), [])

    def test_empty_query_returns_most_recent(self):
        self.add("older", ts="2026-12-01T09:00:00-08:00")
        self.add("newer", ts="2026-12-02T09:00:00-08:00")
        hits = memlib.search(self.conn, "")
        self.assertEqual([h["summary"] for h in hits], ["newer", "older"])


class TestContext(EnvCase):

    def test_block_bounded_and_carries_matches(self):
        for i in range(6):
            self.add("frobnicator status %d all good" % i,
                     body={"reading": "frobnicator nominal " * 10})
        result = memlib.context_block(self.conn, "frobnicator",
                                      budget=600, top_k=5)
        self.assertLessEqual(result["chars"], 600)
        self.assertLessEqual(result["count"], 5)
        self.assertGreaterEqual(result["count"], 1)
        self.assertIn("frobnicator", result["block"])
        self.assertEqual(result["count"], len(result["ids"]))

    def test_no_match_empty_block(self):
        self.add("stored thing")
        result = memlib.context_block(self.conn, "zzqq")
        self.assertEqual(result["count"], 0)
        self.assertEqual(result["block"], "")

    def test_settings_supply_the_default_budget(self):
        with open(os.path.join(self.mem_dir, "ui-state.json"), "w") as fh:
            json.dump({"contextBudget": 300, "contextTopK": 2}, fh)
        self.add("alpha bravo charlie delta echo foxtrot golf hotel",
                 body={"text": "alpha " * 40})
        result = memlib.context_block(self.conn, "alpha")
        self.assertLessEqual(result["chars"], 300)
        self.assertEqual(result["budget"], 300)


def mem_line(kind, body, rid, summary="x", ts="2026-12-02T10:00:00-08:00"):
    return json.dumps({"id": rid, "idStatus": "PROVISIONAL", "ts": ts,
                       "kind": kind, "summary": summary, "body": body})


class TestImport(EnvCase):

    def write_log(self, lines):
        path = os.path.join(self.tess_dir, "mem.jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            for line in lines:
                fh.write(line + "\n")
        return path

    def test_import_maps_dedupes_and_tolerates(self):
        path = self.write_log([
            mem_line("ask", {"model": "m", "prompt": "q1", "reply": "a1",
                             "surface": "conversation"},
                     "id-00000001-0000-8000-8000-000000000001",
                     summary="ask · q1"),
            mem_line("serve", {"model": "m"},
                     "id-00000002-0000-8000-8000-000000000002",
                     summary="serve start"),
            "{corrupt line",
            mem_line("ask", {"model": "m", "prompt": "q1", "reply": "a1",
                             "surface": "conversation"},
                     "id-00000001-0000-8000-8000-000000000001",
                     summary="duplicate id"),
            "",
        ])
        first = memlib.import_jsonl(self.conn, path)
        self.assertEqual(first["imported"], 2)
        self.assertEqual(first["skipped"], 1)
        self.assertEqual(first["badLines"], 1)
        rec = memlib.get_record(
            self.conn, "id-00000001-0000-8000-8000-000000000001")
        self.assertEqual(rec["kind"], "conversation")  # ask -> conversation
        self.assertEqual(rec["source"], "conversation")  # body.surface
        kinds = {k["name"] for k in memlib.list_kinds(self.conn)}
        self.assertIn("serve", kinds)  # auto-registered on import
        second = memlib.import_jsonl(self.conn, path)
        self.assertEqual(second["imported"], 0)
        self.assertEqual(second["skipped"], 3)

    def test_import_missing_file(self):
        result = memlib.import_jsonl(
            self.conn, os.path.join(self.tess_dir, "nope.jsonl"))
        self.assertTrue(result["missing"])
        self.assertEqual(result["imported"], 0)

    def test_import_default_path_is_the_shared_log(self):
        self.write_log([mem_line("note", {}, "id-00000009-0000-8000-8000-000000000009")])
        result = memlib.import_jsonl(self.conn)
        self.assertEqual(result["imported"], 1)


class TestExport(EnvCase):

    def test_export_round_trip_shape(self):
        self.add("one", ts="2026-12-01T09:00:00-08:00")
        self.add("two", ts="2026-12-02T09:00:00-08:00")
        out = os.path.join(self.mem_dir, "dump.jsonl")
        result = memlib.export_jsonl(self.conn, out)
        self.assertEqual(result["count"], 2)
        with open(out, encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
        self.assertEqual([r["summary"] for r in rows], ["one", "two"])
        self.assertEqual(rows[0]["idStatus"], "PROVISIONAL")


class ScriptCase(unittest.TestCase):
    """Subprocess tests for the bin/ scripts."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.mem_dir = os.path.join(self.tmp.name, "imbuuid-mem")
        self.tess_dir = os.path.join(self.tmp.name, "tessera")
        os.makedirs(self.mem_dir)
        os.makedirs(self.tess_dir)
        self.env = dict(os.environ,
                        IMBUUID_MEM_STATE_DIR=self.mem_dir,
                        TESSERA_STATE_DIR=self.tess_dir)

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self, name, *args):
        return subprocess.run([sys.executable,
                               os.path.join(BIN, name), *args],
                              capture_output=True, text=True, env=self.env)

    def test_add_tail_search_context_stats_flow(self):
        out = self.run_script("mem-add", "--kind", "note",
                              "--source", "test", "--summary",
                              "the frobnicator hums at 60 hz",
                              "--body", '{"hz": 60}')
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        rec = json.loads(out.stdout)
        self.assertEqual(rec["kind"], "note")

        tail = json.loads(self.run_script("mem-tail", "5").stdout)
        self.assertEqual(tail["count"], 1)

        hits = json.loads(self.run_script("mem-search", "frobnicator").stdout)
        self.assertEqual(hits["count"], 1)

        ctx = json.loads(self.run_script("mem-context", "frobnicator").stdout)
        self.assertEqual(ctx["count"], 1)
        self.assertIn("frobnicator", ctx["block"])

        plain = self.run_script("mem-context", "--plain", "frobnicator")
        self.assertIn("frobnicator", plain.stdout)

        stats = json.loads(self.run_script("mem-stats").stdout)
        self.assertEqual(stats["records"], 1)
        self.assertEqual(stats["live"], 1)

    def test_add_unknown_kind_fails_loudly(self):
        out = self.run_script("mem-add", "--kind", "nope",
                              "--source", "test", "--summary", "x")
        self.assertEqual(out.returncode, 1)
        self.assertIn("mem-kind add", json.loads(out.stdout)["error"])

    def test_kind_add_via_script_then_write(self):
        out = self.run_script("mem-kind", "add", "telemetry",
                              "Sensor readings")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        out = self.run_script("mem-add", "--kind", "telemetry",
                              "--source", "test", "--summary", "62C")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        kinds = json.loads(self.run_script("mem-kind", "list").stdout)
        names = [k["name"] for k in kinds["kinds"]]
        self.assertIn("telemetry", names)

    def test_probe_reports_the_store(self):
        self.run_script("mem-add", "--kind", "note", "--source", "test",
                        "--summary", "probe me")
        status = json.loads(self.run_script("mem-probe").stdout)
        self.assertIsNone(status["error"])
        self.assertEqual(status["db"]["records"], 1)
        self.assertEqual(status["recent"][0]["summary"], "probe me")
        self.assertEqual(status["settings"]["contextBudget"], 4000)

    def test_import_and_export_via_scripts(self):
        path = os.path.join(self.tess_dir, "mem.jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(mem_line("ask", {"prompt": "q", "reply": "a",
                                      "surface": "conversation"},
                              "id-00000007-0000-8000-8000-000000000007") + "\n")
        out = json.loads(self.run_script("mem-import").stdout)
        self.assertEqual(out["imported"], 1)
        out = json.loads(self.run_script("mem-import").stdout)
        self.assertEqual(out["imported"], 0)
        dump = os.path.join(self.mem_dir, "dump.jsonl")
        out = json.loads(self.run_script("mem-export", dump).stdout)
        self.assertEqual(out["count"], 1)

    def test_state_roundtrip_and_clamps(self):
        run = lambda *a: subprocess.run(  # noqa: E731
            ["bash", os.path.join(BIN, "mem-state"), *a],
            capture_output=True, text=True, env=self.env)
        got = json.loads(run("get").stdout)
        self.assertEqual(got, {"contextBudget": 4000, "contextTopK": 5,
                               "expanded": False, "activeTab": "log"})
        run("set", "contextBudget", "8000")
        run("set", "contextTopK", "99")
        got = json.loads(run("get").stdout)
        self.assertEqual(got["contextBudget"], 8000)
        self.assertEqual(got["contextTopK"], 20)  # clamped to the ceiling
        bad = run("set", "nope", "1")
        self.assertEqual(bad.returncode, 2)

    def test_state_corrupt_file_preserved_aside(self):
        path = os.path.join(self.mem_dir, "ui-state.json")
        with open(path, "w") as fh:
            fh.write("{corrupt")
        run = subprocess.run(
            ["bash", os.path.join(BIN, "mem-state"), "set",
             "contextTopK", "3"],
            capture_output=True, text=True, env=self.env)
        self.assertEqual(run.returncode, 0, run.stderr)
        names = os.listdir(self.mem_dir)
        self.assertTrue(any(n.startswith("ui-state.json.corrupt-")
                            for n in names))


if __name__ == "__main__":
    unittest.main()
