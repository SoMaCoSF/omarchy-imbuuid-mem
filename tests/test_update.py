#!/usr/bin/env python3
# Tests for the in-panel update contract (SOM-DOC-11016, landed
# for imbuuid-mem in SOM-DOC-11037): the check verb's four typed
# states, and the apply verb end-to-end against a fake
# installed copy + a local git repo standing in for the
# published one (the manager-panel test pattern).
#
# Run: python3 -m unittest discover -s tests -v

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
BIN = os.path.join(PLUGIN, "bin")

_loader = importlib.machinery.SourceFileLoader(
    "memupdate", os.path.join(BIN, "memupdate.py"))
_spec = importlib.util.spec_from_loader("memupdate", _loader)
memupdate = importlib.util.module_from_spec(_spec)
_loader.exec_module(memupdate)


def write_manifest(path, version):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"id": "somacomarchy.imbuuid-mem",
                   "version": version, "name": "Imbuuid Memory"},
                  fh, indent=2)


def copy_tree(dst):
    shutil.copytree(PLUGIN, dst, ignore=shutil.ignore_patterns(
        "__pycache__", "*.bk-*", "dist"))


class CheckStateCase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raw = os.path.join(self.tmp.name, "manifest.json")
        memupdate.RAW_URL = "file://" + self.raw
        memupdate.REPO_URL = "file://" + self.tmp.name
        self._installed = memupdate.installed_manifest
        memupdate.installed_manifest = lambda: {
            "id": "somacomarchy.imbuuid-mem", "version": "0.1.0"}

    def tearDown(self):
        memupdate.installed_manifest = self._installed
        self.tmp.cleanup()

    def component(self, result):
        self.assertEqual(result["contract"], 1)
        self.assertEqual(len(result["components"]), 1)
        return result["components"][0]

    def test_current(self):
        write_manifest(self.raw, "0.1.0")
        result = memupdate.check_update()
        self.assertEqual(result["state"], "current")
        comp = self.component(result)
        self.assertEqual(comp["current"]["version"], "0.1.0")
        self.assertEqual(comp["upstream"]["version"], "0.1.0")
        self.assertEqual(comp["upstream"]["graded"], "primary")
        self.assertTrue(comp["checked"])

    def test_available(self):
        write_manifest(self.raw, "0.2.0")
        result = memupdate.check_update()
        self.assertEqual(result["state"], "available")
        comp = self.component(result)
        self.assertEqual(comp["upstream"]["version"], "0.2.0")

    def test_ahead_is_a_fact_not_an_offer(self):
        write_manifest(self.raw, "0.0.9")
        result = memupdate.check_update()
        self.assertEqual(result["state"], "ahead")
        self.assertEqual(self.component(result)["state"], "ahead")

    def test_unreachable_is_unknown_with_reason(self):
        memupdate.RAW_URL = "file://" + os.path.join(
            self.tmp.name, "absent.json")
        result = memupdate.check_update()
        self.assertEqual(result["state"], "unknown")
        self.assertTrue(self.component(result)["reason"])

    def test_compare_versions(self):
        self.assertGreater(memupdate.compare_versions("0.2.0", "0.1.9"), 0)
        self.assertLess(memupdate.compare_versions("0.1.0", "0.2.0"), 0)
        self.assertEqual(memupdate.compare_versions("1.0.0", "1.0.0"), 0)
        self.assertIsNone(memupdate.compare_versions("dev", "0.1.0"))


class ApplyCase(unittest.TestCase):
    """The whole apply, subprocess-level: a fake installed copy
    of this tree, a local git repo as the published source."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        self.state = os.path.join(root, "state")
        os.makedirs(self.state)
        # The installed copy: the tree as it stands (its version
        # read from its own manifest).
        self.installed = os.path.join(
            root, "plugins", "somacomarchy.imbuuid-mem")
        os.makedirs(os.path.dirname(self.installed))
        copy_tree(self.installed)
        with open(os.path.join(self.installed, "manifest.json"),
                  encoding="utf-8") as fh:
            self.installed_version = json.load(fh)["version"]
        # The published repo: the same tree one patch ahead, so
        # the test does not depend on the tree's current version.
        parts = [int(p) for p in self.installed_version.split(".")]
        parts[-1] += 1
        self.target_version = ".".join(str(p) for p in parts)
        self.repo = os.path.join(root, "repo")
        copy_tree(self.repo)
        write_manifest(os.path.join(self.repo, "manifest.json"),
                       self.target_version)
        subprocess.run(["git", "init", "-q"], cwd=self.repo,
                       check=True)
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c",
                        "user.name=t", "commit", "-qm", "next"],
                       cwd=self.repo, check=True)
        self.env = dict(
            os.environ,
            IMBUUID_MEM_STATE_DIR=self.state,
            IMBUUID_MEM_REPO_URL="file://" + self.repo,
            IMBUUID_MEM_UPDATE_RAW_URL="file://" + os.path.join(
                self.repo, "manifest.json"))

    def tearDown(self):
        self.tmp.cleanup()

    def run_bin(self, name):
        return subprocess.run(
            [sys.executable, os.path.join(self.installed, "bin", name)],
            capture_output=True, text=True, env=self.env)

    def installed_manifest(self):
        with open(os.path.join(self.installed, "manifest.json"),
                  encoding="utf-8") as fh:
            return json.load(fh)

    def test_check_then_apply_then_current(self):
        out = self.run_bin("mem-update-check")
        self.assertEqual(out.returncode, 0, out.stderr)
        check = json.loads(out.stdout)
        self.assertEqual(check["state"], "available")
        self.assertEqual(
            check["components"][0]["upstream"]["version"],
            self.target_version)

        out = self.run_bin("mem-update")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        last = [ln for ln in out.stdout.splitlines() if ln][-1]
        self.assertEqual(
            last, "verdict: updated plugin %s -> %s — restart"
            " the shell to load it"
            % (self.installed_version, self.target_version))
        self.assertEqual(self.installed_manifest()["version"],
                         self.target_version)
        # The snapshot of the old tree is in the state dir's
        # backups — never inside a plugins dir.
        backups = os.path.join(self.state, "backups")
        snaps = os.listdir(backups)
        self.assertEqual(len(snaps), 1)
        with open(os.path.join(backups, snaps[0], "manifest.json"),
                  encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["version"],
                             self.installed_version)
        self.assertNotIn("backups", os.listdir(
            os.path.join(self.tmp.name, "plugins")))
        # The update receipted itself in the store.
        out = subprocess.run(
            [sys.executable,
             os.path.join(self.installed, "bin", "mem-tail"),
             "5", "--kind", "panel"],
            capture_output=True, text=True, env=self.env)
        records = json.loads(out.stdout)["records"]
        updates = [b for b in records if "update" in b.get("body", {})]
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0]["body"]["update"]["to"],
                         self.target_version)
        # A second run reads current and changes nothing.
        out = self.run_bin("mem-update")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        last = [ln for ln in out.stdout.splitlines() if ln][-1]
        self.assertTrue(last.startswith("verdict: already current"))

    def test_ahead_refuses_and_leaves_the_tree(self):
        write_manifest(os.path.join(self.installed, "manifest.json"),
                       "0.3.0")
        before = sorted(os.listdir(self.installed))
        out = self.run_bin("mem-update")
        self.assertEqual(out.returncode, 1)
        self.assertIn("ahead of the published", out.stdout)
        self.assertEqual(self.installed_manifest()["version"], "0.3.0")
        self.assertEqual(sorted(os.listdir(self.installed)), before)


if __name__ == "__main__":
    unittest.main()
