"""somacomarchy.imbuuid-mem update logic, per the fleet UPDATE
contract (SOM-DOC-11016): a check verb printing one typed state
(current / available / ahead / unknown-with-reason) and an apply
verb running snapshot -> fetch -> install -> verdict, its last
stdout line exactly one `verdict:` line.

Upstream is this plugin's own repo,
SoMaCoSF/omarchy-imbuuid-mem (one plugin per repo, manifest at
its root — SOM-DOC-11024). Sources are graded: the repo's raw
manifest fetch is primary; a git ls-remote comparison is the
fallback, used only when the primary yields nothing. Versions
compare as versions (numeric dotted compare); string inequality
is never a compare. An installed build ahead of the published
one is a fact to state, never an update to offer, and apply
refuses to overwrite it.

Apply mechanics follow the manager's proven pattern
(SOM-DOC-11027): clone the plugin's own repo into the state
dir, verify the clone's manifest id, snapshot the installed
tree into the state dir's backups/ (NEVER inside the plugins
dir — a backup there reads as a duplicate plugin), copy the
clone root over the install, and receipt the update as a kind
`panel` record in the store it just updated.

Test seams (env): IMBUUID_MEM_REPO_URL overrides the repo URL;
IMBUUID_MEM_UPDATE_RAW_URL overrides the raw manifest URL.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import memlib

PLUGIN_ID = memlib.PLUGIN_ID
REPO_URL = os.environ.get(
    "IMBUUID_MEM_REPO_URL",
    "https://github.com/SoMaCoSF/omarchy-imbuuid-mem")
RAW_URL = os.environ.get(
    "IMBUUID_MEM_UPDATE_RAW_URL",
    "https://raw.githubusercontent.com/SoMaCoSF/"
    "omarchy-imbuuid-mem/main/manifest.json")


def plugin_root():
    # bin/ lives one level under the plugin root.
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read_json_file(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def installed_manifest():
    data = read_json_file(os.path.join(plugin_root(), "manifest.json"))
    return data if isinstance(data, dict) else None


def compare_versions(a, b):
    """Dotted-numeric compare: -1, 0, 1, or None when either
    side is not orderable (the contract: unorderable is
    unknown, never a guess)."""
    def parts(v):
        if not isinstance(v, str) or not v:
            return None
        out = []
        for piece in v.strip().lstrip("v").split("."):
            m = re.match(r"^(\d+)", piece)
            if not m:
                return None
            out.append(int(m.group(1)))
        return out
    pa, pb = parts(a), parts(b)
    if pa is None or pb is None:
        return None
    n = max(len(pa), len(pb))
    pa += [0] * (n - len(pa))
    pb += [0] * (n - len(pb))
    if pa < pb:
        return -1
    if pa > pb:
        return 1
    return 0


def classify(current, latest):
    cmp = compare_versions(current, latest)
    if cmp is None:
        return "unknown"
    if cmp == 0:
        return "current"
    return "available" if cmp < 0 else "ahead"


def run_cmd(cmd, timeout=60):
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout)
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except FileNotFoundError:
        return 127, "%s: not found on PATH" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "%s: timed out after %ss" % (cmd[0], timeout)


def _tail(out):
    return out.strip().splitlines()[-1] if out.strip() else ""


def _fetch_raw_manifest(url):
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "imbuuid-mem-update-check"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _pin_state(runner):
    """Fallback source: compare the installed checkout's HEAD
    against the remote's. Pins order only by ancestry; a
    differing pin whose ancestry cannot be checked is unknown
    with the contract's reason."""
    root = plugin_root()
    if not os.path.isdir(os.path.join(root, ".git")):
        return None, None, ("the installed plugin is not a git "
                            "checkout and the manifest fetch "
                            "yielded nothing")
    rc, out = runner(["git", "-C", root, "rev-parse", "HEAD"])
    if rc != 0:
        return None, None, "git rev-parse HEAD failed: %s" % _tail(out)
    local = out.strip()
    rc, out = runner(["git", "ls-remote", REPO_URL, "HEAD"])
    if rc != 0 or not out.strip():
        return None, None, ("git ls-remote failed: %s"
                            % (_tail(out) or "no answer"))
    remote = out.split()[0].strip()
    if remote == local:
        return "current", remote, None
    rc, _ = runner(["git", "-C", root, "cat-file", "-e", remote])
    if rc != 0:
        return None, remote, ("pins differ and ancestry cannot be "
                              "checked without fetching")
    rc, _ = runner(["git", "-C", root, "merge-base", "--is-ancestor",
                    local, remote])
    if rc == 0:
        return "available", remote, None
    rc, _ = runner(["git", "-C", root, "merge-base", "--is-ancestor",
                    remote, local])
    if rc == 0:
        return "ahead", remote, None
    return None, remote, ("pins differ and neither is an ancestor "
                          "of the other")


def check_update(runner=None):
    """The contract check: one JSON object, typed state, every
    failure degraded into the JSON with its reason."""
    runner = runner or run_cmd
    man = installed_manifest()
    current = man.get("version") if man else None
    component = {
        "name": "plugin",
        "current": {"version": current, "pin": None},
        "upstream": {"version": None, "pin": None, "source": None,
                     "graded": None},
        "checked": False,
        "state": "unknown",
        "reason": None,
    }
    if current is None:
        component["reason"] = ("the installed manifest.json cannot "
                               "be read — no honest verdict")
        return _check_result(component)
    upstream = _fetch_raw_manifest(RAW_URL)
    if upstream is not None and upstream.get("version"):
        latest = upstream["version"]
        component["upstream"].update(
            {"version": latest, "source": "manifest",
             "graded": "primary"})
        component["checked"] = True
        component["state"] = classify(current, latest)
        if component["state"] == "unknown":
            component["reason"] = (
                "versions could not be compared (installed %r, "
                "published %r)" % (current, latest))
        return _check_result(component)
    # Primary yielded nothing: the ls-remote fallback.
    state, pin, reason = _pin_state(runner)
    component["upstream"].update(
        {"pin": pin, "source": "ls-remote", "graded": "fallback"})
    if state is not None:
        component["checked"] = True
        component["state"] = state
    else:
        component["reason"] = reason
    return _check_result(component)


def _check_result(component):
    return {
        "contract": 1,
        "pluginId": PLUGIN_ID,
        "checkedAt": memlib.now_ts(),
        "state": component["state"],
        "components": [component],
    }


def clone_dir():
    return os.path.join(memlib.state_dir(), "clones", PLUGIN_ID)


def _clone_or_pull(url, dest, runner):
    if os.path.isdir(os.path.join(dest, ".git")):
        rc, out = runner(["git", "-C", dest, "remote", "get-url",
                          "origin"])
        if rc == 0 and out.strip() == url:
            rc, out = runner(["git", "-C", dest, "pull", "--ff-only"])
            if rc == 0:
                return True, "pull", None
            return False, "pull", ("git pull failed (exit %s): %s"
                                   % (rc, _tail(out)))
        shutil.rmtree(dest)
    elif os.path.isdir(dest):
        shutil.rmtree(dest)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    rc, out = runner(["git", "clone", url, dest], timeout=300)
    if rc != 0:
        return False, "clone", ("git clone failed (exit %s): %s"
                                % (rc, _tail(out)))
    return True, "clone", None


class _Lock:
    """Apply refuses to run concurrently with itself (pidfile)."""

    def __init__(self):
        self.path = os.path.join(memlib.state_dir(), "update.lock")
        self.acquired = False

    def __enter__(self):
        os.makedirs(memlib.state_dir(), exist_ok=True)
        if os.path.exists(self.path):
            try:
                pid = int(open(self.path).read().strip())
                os.kill(pid, 0)
                raise RuntimeError(
                    "another mem-update is running (pid %d)" % pid)
            except (ValueError, ProcessLookupError):
                pass  # stale lock; take it
            except PermissionError:
                raise RuntimeError(
                    "another mem-update is running (pid in %s)"
                    % self.path)
        with open(self.path, "w") as fh:
            fh.write(str(os.getpid()))
        self.acquired = True
        return self

    def __exit__(self, *exc):
        if self.acquired:
            try:
                os.unlink(self.path)
            except OSError:
                pass


def apply_update(runner=None):
    """The contract apply: snapshot -> fetch -> install ->
    verdict. Returns (progress_lines, verdict_line); the caller
    prints progress then the verdict LAST."""
    runner = runner or run_cmd
    lines = []

    def fail(step, reason):
        return lines, "verdict: failed at step %s: %s" % (step, reason)

    try:
        with _Lock():
            return _apply_locked(runner, lines, fail)
    except RuntimeError as exc:
        return fail("check", str(exc))


def _apply_locked(runner, lines, fail):
    check = check_update(runner)
    comp = check["components"][0]
    state = comp["state"]
    current = comp["current"]["version"]
    if state == "current":
        return lines, "verdict: already current (%s)" % current
    if state == "ahead":
        return fail("check",
                    "installed %s is ahead of the published %s — "
                    "refusing to overwrite a newer local build"
                    % (current, comp["upstream"]["version"]))
    if state != "available":
        return fail("check", "no honest update verdict: %s"
                    % (comp["reason"] or state))
    target_version = comp["upstream"]["version"]

    # fetch: clone the plugin's own repo into the state dir.
    dest = clone_dir()
    ok, action, err = _clone_or_pull(REPO_URL, dest, runner)
    if not ok:
        return fail("fetch", "could not %s %s: %s"
                    % (action, REPO_URL, err))
    lines.append("mem-update: %s: %s -> %s" % (action, REPO_URL, dest))
    src_manifest = read_json_file(os.path.join(dest, "manifest.json"))
    if not isinstance(src_manifest, dict):
        return fail("fetch", "the cloned repo has no readable "
                    "manifest.json")
    if src_manifest.get("id") != PLUGIN_ID:
        return fail("fetch",
                    "the cloned repo's manifest id is %r, not %r — "
                    "refusing to install a mismatched plugin"
                    % (src_manifest.get("id"), PLUGIN_ID))
    if compare_versions(src_manifest.get("version"),
                        target_version) != 0:
        return fail("fetch",
                    "the clone's manifest reads %s but the check "
                    "promised %s — refusing to install on a "
                    "disagreement"
                    % (src_manifest.get("version"), target_version))

    root = plugin_root()
    # snapshot: OUTSIDE the plugins dir (contract C3) — the
    # plugin's own state dir, backups/<timestamp>/.
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = os.path.join(memlib.state_dir(), "backups", stamp)
    try:
        os.makedirs(os.path.dirname(backup), exist_ok=True)
        shutil.copytree(root, backup,
                        ignore=shutil.ignore_patterns("__pycache__"))
    except Exception as exc:
        return fail("snapshot", "could not copy the installed "
                    "plugin to %s (%s) — not installing" % (backup, exc))
    lines.append("mem-update: snapshot: pre-update copy at %s" % backup)

    # install: replace the installed tree's contents with the
    # clone's (the clone's root IS the plugin). The state dir —
    # the store itself — is not in the tree and is untouched.
    try:
        for name in os.listdir(root):
            path = os.path.join(root, name)
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            else:
                os.unlink(path)
        for name in os.listdir(dest):
            if name in (".git", "__pycache__"):
                continue
            src = os.path.join(dest, name)
            dst = os.path.join(root, name)
            if os.path.isdir(src):
                shutil.copytree(src, dst,
                                ignore=shutil.ignore_patterns(
                                    "__pycache__"))
            else:
                shutil.copy2(src, dst)
    except Exception as exc:
        return fail("install", "could not copy the clone into %s "
                    "(%s) — the snapshot at %s holds the previous "
                    "build" % (root, exc, backup))
    lines.append("mem-update: installed %s from the repo clone"
                 % target_version)

    # Receipt: the update is a panel event in the store (ST5
    # reads these). Best-effort — the install already landed.
    try:
        conn = memlib.open_db()
        memlib.add_record(
            conn, kind="panel", source=PLUGIN_ID,
            summary="update: imbuuid-mem %s -> %s"
                    % (current, target_version),
            body={"surface": "imbuuid-mem",
                  "update": {"from": current, "to": target_version,
                             "repo": REPO_URL, "snapshot": backup}})
        conn.close()
    except Exception:
        lines.append("mem-update: note: the update landed but its "
                     "receipt record could not be written")
    return lines, ("verdict: updated plugin %s -> %s — restart the "
                   "shell to load it" % (current, target_version))
