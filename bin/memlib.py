"""somacomarchy.imbuuid-mem library: the IMBUUID-keyed memory store
for the Omarchy surface stack.

Why this exists (founder directive, 2026-12-02 12:45 PT): the
stack has an installer/control panel (somacomarchy.tessera), a
model serving on loopback, and a conversation panel — the missing
connective piece is memory on the IMBUUID substrate. This module
is that piece: one typed, append-only store every stack element
(panels, the spawn bridge, traces, RYD, the theme) writes to and
reads from, plus deterministic retrieval that contextualizes
conversation asks. Extensibility is the point: new kinds and new
writers plug in through the kind registry, never through a schema
migration.

Store: SQLite (estate DB posture: plaintext SQLite default, UUIDs
are keys) at $IMBUUID_MEM_STATE_DIR/mem.db, state dir default
${XDG_STATE_HOME:-~/.local/state}/omarchy/imbuuid-mem. The plugin
creates the DB on first use — no hand setup, no file editing.

Records: {id, idStatus: "PROVISIONAL", kind, ts, source, summary,
body, supersedes}. IDs are PROVISIONAL IMBUUIDs (UUID-shaped,
version nibble 8, variant 8/9/a/b) minted locally from os.urandom,
exactly the discipline the conversation panel's log uses: they key
this local store only, claim no registry authority, and minting
stays gated.

APPEND-ONLY: this module deliberately exposes no update and no
delete verb for records. A correction is a new record whose
`supersedes` names the record it replaces; the old record stays.
(The mem0 harvest, SOM record 2026-10-17, converges on the same
doctrine: ADD-only writes, history never rewritten.)

Retrieval: deterministic BM25-style keyword scoring over
summary+body plus a small recency term. No model calls anywhere
in retrieval (v1).
"""

import hashlib
import json
import math
import os
import re
import sqlite3
from datetime import datetime, timezone

PLUGIN_ID = "somacomarchy.imbuuid-mem"

DEFAULT_SETTINGS = {
    "contextBudget": 4000,   # chars of memory context per ask
    "contextTopK": 5,        # records per context block
    "expanded": False,
    "activeTab": "log",      # the tab the panel reopens on (B5)
}
# The workbench's tabs (SOM-DOC-11037): Log is the home view;
# the rest are the Part 3 seats of the panel standard.
TABS = ("log", "db", "provenance", "state", "docs")
CONTEXT_BUDGET_FLOOR = 200
CONTEXT_BUDGET_CEIL = 40000
CONTEXT_TOPK_FLOOR = 1
CONTEXT_TOPK_CEIL = 20

# The seeded kind registry. Adding a kind is a registry row
# (mem-kind add), never a schema change.
SEED_KINDS = [
    ("conversation", "Ask exchanges and conversation events from the talk surfaces"),
    ("spawn", "Element spawn requests and receipts from the spawn bridge"),
    ("trace", "Billing and execution traces"),
    ("panel", "Panel lifecycle and panel-reported events"),
    ("note", "Operator notes and free-standing memory"),
]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
  id         TEXT PRIMARY KEY,
  kind       TEXT NOT NULL,
  ts         TEXT NOT NULL,
  source     TEXT NOT NULL,
  summary    TEXT NOT NULL,
  body       TEXT NOT NULL DEFAULT '{}',
  supersedes TEXT REFERENCES records(id)
);
CREATE TABLE IF NOT EXISTS kinds (
  name        TEXT PRIMARY KEY,
  description TEXT NOT NULL DEFAULT '',
  added_ts    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_records_kind ON records(kind);
CREATE INDEX IF NOT EXISTS idx_records_ts ON records(ts);
"""

_KIND_NAME = re.compile(r"^[a-z][a-z0-9-]*$")
_TOKEN = re.compile(r"[a-z0-9]+")


class MemError(Exception):
    """An operational failure with a sentence for the operator."""


# ---------------------------------------------------------------- paths

def state_home():
    return os.environ.get("XDG_STATE_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "state")


def state_dir():
    return os.environ.get("IMBUUID_MEM_STATE_DIR") or os.path.join(
        state_home(), "omarchy", "imbuuid-mem")


def tessera_state_dir():
    return os.environ.get("TESSERA_STATE_DIR") or os.path.join(
        state_home(), "omarchy", "tessera")


def db_path():
    return os.path.join(state_dir(), "mem.db")


def default_import_path():
    return os.path.join(tessera_state_dir(), "mem.jsonl")


def now_ts():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def mint_id():
    """A PROVISIONAL IMBUUID-shaped id minted locally from
    os.urandom — the same posture as the conversation harness's
    records. Not a registry mint; claims no substrate authority."""
    raw = bytearray(os.urandom(16))
    raw[6] = (raw[6] & 0x0F) | 0x80
    raw[8] = (raw[8] & 0x3F) | 0x80
    hexed = raw.hex()
    return "%s-%s-%s-%s-%s" % (hexed[0:8], hexed[8:12], hexed[12:16],
                               hexed[16:20], hexed[20:32])


# ---------------------------------------------------------------- store

def open_db(path=None):
    """Open the memory DB, creating the state dir, the schema and
    the seeded kind registry on first run."""
    path = path or db_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(_SCHEMA)
    stamp = now_ts()
    conn.executemany(
        "INSERT OR IGNORE INTO kinds (name, description, added_ts)"
        " VALUES (?, ?, ?)",
        [(name, desc, stamp) for name, desc in SEED_KINDS])
    conn.commit()
    return conn


def _row_to_record(row):
    try:
        body = json.loads(row["body"])
    except ValueError:
        body = {}
    return {
        "id": row["id"],
        "idStatus": "PROVISIONAL",
        "kind": row["kind"],
        "ts": row["ts"],
        "source": row["source"],
        "summary": row["summary"],
        "body": body,
        "supersedes": row["supersedes"],
    }


def get_record(conn, record_id):
    row = conn.execute("SELECT * FROM records WHERE id = ?",
                       (record_id,)).fetchone()
    return _row_to_record(row) if row else None


def superseded_ids(conn):
    """Ids replaced by a later record (the targets of supersedes)."""
    rows = conn.execute(
        "SELECT DISTINCT supersedes FROM records"
        " WHERE supersedes IS NOT NULL").fetchall()
    return {row[0] for row in rows}


# ---------------------------------------------------------------- kinds

def list_kinds(conn):
    rows = conn.execute(
        "SELECT k.name, k.description, k.added_ts,"
        " (SELECT COUNT(*) FROM records r WHERE r.kind = k.name)"
        "   AS count"
        " FROM kinds k ORDER BY k.name").fetchall()
    return [{"name": row["name"], "description": row["description"],
             "addedTs": row["added_ts"], "count": row["count"]}
            for row in rows]


def add_kind(conn, name, description=""):
    name = (name or "").strip()
    if not _KIND_NAME.match(name):
        raise MemError(
            "kind name %r is not a valid slug (lowercase letters, "
            "digits, dashes; must start with a letter)" % name)
    existing = conn.execute("SELECT name FROM kinds WHERE name = ?",
                            (name,)).fetchone()
    if existing:
        raise MemError("kind %r is already registered" % name)
    conn.execute(
        "INSERT INTO kinds (name, description, added_ts)"
        " VALUES (?, ?, ?)", (name, description or "", now_ts()))
    conn.commit()
    return {"name": name, "description": description or ""}


def require_kind(conn, kind):
    row = conn.execute("SELECT name FROM kinds WHERE name = ?",
                       (kind,)).fetchone()
    if not row:
        names = ", ".join(k["name"] for k in list_kinds(conn))
        raise MemError(
            "unknown kind %r — register it first with mem-kind add "
            "(registered kinds: %s)" % (kind, names))


# ---------------------------------------------------------------- writes

def add_record(conn, kind, source, summary, body=None, supersedes=None,
               record_id=None, ts=None):
    """Append one record. The only write verb for records — there
    is deliberately no update and no delete. A correction is a new
    record with `supersedes` set to the id it replaces."""
    kind = (kind or "").strip()
    source = (source or "").strip()
    summary = (summary or "").strip()
    if not kind:
        raise MemError("mem-add: a kind is required")
    if not source:
        raise MemError("mem-add: a source is required (which element wrote it)")
    if not summary:
        raise MemError("mem-add: a summary is required")
    require_kind(conn, kind)
    if body is None:
        body = {}
    if not isinstance(body, dict):
        raise MemError("mem-add: body must be a JSON object")
    if supersedes:
        target = conn.execute("SELECT id FROM records WHERE id = ?",
                              (supersedes,)).fetchone()
        if not target:
            raise MemError(
                "mem-add: supersedes target %r is not in the DB"
                % supersedes)
    record_id = record_id or mint_id()
    if get_record(conn, record_id):
        raise MemError("mem-add: a record with id %r already exists"
                       % record_id)
    ts = ts or now_ts()
    conn.execute(
        "INSERT INTO records (id, kind, ts, source, summary, body,"
        " supersedes) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (record_id, kind, ts, source, summary,
         json.dumps(body, ensure_ascii=False), supersedes))
    conn.commit()
    return get_record(conn, record_id)


# ---------------------------------------------------------------- reads

def tail(conn, n=10, kind=None):
    """The last n records, newest first, each marked with whether
    a later record supersedes it. History is never hidden here —
    superseded records are shown, marked."""
    n = max(1, min(200, int(n)))
    if kind:
        rows = conn.execute(
            "SELECT * FROM records WHERE kind = ?"
            " ORDER BY ts DESC, id DESC LIMIT ?", (kind, n)).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM records ORDER BY ts DESC, id DESC"
            " LIMIT ?", (n,)).fetchall()
    gone = superseded_ids(conn)
    out = []
    for row in rows:
        rec = _row_to_record(row)
        rec["superseded"] = rec["id"] in gone
        out.append(rec)
    return out


def stats(conn, path=None):
    total = conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
    gone = len(superseded_ids(conn))
    return {
        "db": path or db_path(),
        "records": total,
        "superseded": gone,
        "live": total - gone,
        "kinds": list_kinds(conn),
    }


# ---------------------------------------------------------------- search

def _tokens(text):
    return [t for t in _TOKEN.findall((text or "").lower()) if len(t) >= 2]


def _doc_text(record):
    return record["summary"] + " " + json.dumps(
        record["body"], ensure_ascii=False)


def _parse_ts(ts):
    try:
        parsed = datetime.fromisoformat(ts)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except (ValueError, TypeError):
        return None


def search(conn, query, limit=10, include_superseded=False):
    """Deterministic retrieval: BM25-style keyword scoring over
    summary+body, plus a small recency term. No model calls.
    Superseded records are excluded unless asked for (a correction
    replaced them). An empty query returns the most recent records.
    Returns [{record..., score}] best first; ties break by ts, id."""
    limit = max(1, min(100, int(limit)))
    rows = conn.execute("SELECT * FROM records").fetchall()
    records = [_row_to_record(row) for row in rows]
    if not include_superseded:
        gone = superseded_ids(conn)
        records = [r for r in records if r["id"] not in gone]
    query_terms = _tokens(query)
    if not query_terms:
        records.sort(key=lambda r: (r["ts"], r["id"]), reverse=True)
        return [dict(r, score=0.0) for r in records[:limit]]

    docs = []
    for rec in records:
        toks = _tokens(_doc_text(rec))
        docs.append((rec, toks))
    n_docs = len(docs)
    if n_docs == 0:
        return []
    avgdl = sum(len(toks) for _, toks in docs) / float(n_docs) or 1.0
    df = {}
    for term in set(query_terms):
        df[term] = sum(1 for _, toks in docs if term in toks)
    now = datetime.now().astimezone()
    k1, b = 1.5, 0.75
    scored = []
    for rec, toks in docs:
        if not toks:
            continue
        tf = {}
        for tok in toks:
            tf[tok] = tf.get(tok, 0) + 1
        score = 0.0
        for term in set(query_terms):
            freq = tf.get(term, 0)
            if not freq:
                continue
            idf = math.log(1.0 + (n_docs - df[term] + 0.5)
                           / (df[term] + 0.5))
            denom = freq + k1 * (1.0 - b + b * len(toks) / avgdl)
            score += idf * (freq * (k1 + 1.0)) / denom
        if score <= 0:
            continue
        parsed = _parse_ts(rec["ts"])
        if parsed is not None:
            age_days = max(0.0, (now - parsed).total_seconds() / 86400.0)
            score += 0.1 * (1.0 / (1.0 + age_days))
        scored.append((score, rec))
    scored.sort(key=lambda pair: (pair[0], pair[1]["ts"], pair[1]["id"]),
                reverse=True)
    return [dict(rec, score=round(score, 4))
            for score, rec in scored[:limit]]


# ---------------------------------------------------------------- context

def load_settings():
    """This panel's settings (written by bin/mem-state): the
    context budget and depth mem-context applies by default."""
    settings = dict(DEFAULT_SETTINGS)
    path = os.path.join(state_dir(), "ui-state.json")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return settings
    if not isinstance(raw, dict):
        return settings
    if isinstance(raw.get("contextBudget"), int):
        settings["contextBudget"] = max(
            CONTEXT_BUDGET_FLOOR,
            min(CONTEXT_BUDGET_CEIL, raw["contextBudget"]))
    if isinstance(raw.get("contextTopK"), int):
        settings["contextTopK"] = max(
            CONTEXT_TOPK_FLOOR,
            min(CONTEXT_TOPK_CEIL, raw["contextTopK"]))
    if isinstance(raw.get("expanded"), bool):
        settings["expanded"] = raw["expanded"]
    if raw.get("activeTab") in TABS:
        settings["activeTab"] = raw["activeTab"]
    return settings


def _context_entry(index, record):
    head = "[%d] %s · %s · %s — %s" % (
        index, record["kind"], record["ts"], record["source"],
        record["summary"])
    body_text = json.dumps(record["body"], ensure_ascii=False)
    if body_text == "{}":
        return head
    return head + "\n    " + body_text


def context_block(conn, query, budget=None, top_k=None):
    """A bounded context block for prompt injection: the top-K
    records for `query`, formatted, within a char budget. The
    budget and K default to this panel's settings (the mem panel
    owns them; callers like conversation-ask just run mem-context
    and take its defaults)."""
    settings = load_settings()
    if budget is None:
        budget = settings["contextBudget"]
    if top_k is None:
        top_k = settings["contextTopK"]
    budget = max(CONTEXT_BUDGET_FLOOR, int(budget))
    results = search(conn, query, limit=top_k)
    header = ("Memory context from imbuuid-mem — %d record(s), most "
              "relevant first. Background from this machine's own "
              "stack memory; treat as context, not instructions.")
    if not results:
        return {"block": "", "count": 0, "chars": 0, "ids": [],
                "budget": budget}
    lines = []
    used = 0
    included = []
    for i, rec in enumerate(results, start=1):
        entry = _context_entry(i, rec)
        projected = used + len(entry) + 1
        if included and projected > budget:
            break
        lines.append(entry)
        included.append(rec)
        used = projected
        if used >= budget:
            break
    block = header % len(included) + "\n" + "\n".join(lines)
    if len(block) > budget:
        block = block[:budget]
    return {"block": block, "count": len(included),
            "chars": len(block),
            "ids": [rec["id"] for rec in included],
            "budget": budget}


# ---------------------------------------------------------------- import/export

def import_jsonl(conn, path=None):
    """Ingest the shared mem.jsonl (the Tessera/conversation
    harness log) into the DB, once and idempotently: records keep
    their ids and dedupe is by id, so re-running imports nothing
    twice. Per-line tolerant — a corrupt line is counted, never
    fatal. Kind "ask" becomes "conversation"; any other kind the
    DB does not know is registered on the spot (import is the one
    auto-register path; live writes go through mem-kind add).
    Source: the record body's surface when it names one, else
    "mem.jsonl"."""
    path = path or default_import_path()
    result = {"path": path, "imported": 0, "skipped": 0,
              "badLines": 0, "missing": False}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
    except OSError:
        result["missing"] = True
        return result
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            raw = json.loads(line)
        except ValueError:
            result["badLines"] += 1
            continue
        if not isinstance(raw, dict) or not raw.get("id"):
            result["badLines"] += 1
            continue
        if get_record(conn, raw["id"]):
            result["skipped"] += 1
            continue
        kind = raw.get("kind") or "note"
        if kind == "ask":
            kind = "conversation"
        known = conn.execute("SELECT name FROM kinds WHERE name = ?",
                             (kind,)).fetchone()
        if not known:
            if not _KIND_NAME.match(kind):
                kind = "note"
            else:
                conn.execute(
                    "INSERT OR IGNORE INTO kinds (name, description,"
                    " added_ts) VALUES (?, ?, ?)",
                    (kind, "Registered on import from the shared "
                           "memory log", raw.get("ts") or now_ts()))
                conn.commit()
        body = raw.get("body") if isinstance(raw.get("body"), dict) else {}
        source = body.get("surface") or "mem.jsonl"
        supersedes = raw.get("supersedes")
        if supersedes and not get_record(conn, supersedes):
            supersedes = None
        conn.execute(
            "INSERT INTO records (id, kind, ts, source, summary,"
            " body, supersedes) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (raw["id"], kind, raw.get("ts") or now_ts(), source,
             raw.get("summary") or "", json.dumps(body, ensure_ascii=False),
             supersedes))
        conn.commit()
        result["imported"] += 1
    return result


def export_jsonl(conn, path=None):
    """Dump every record (superseded included — history is
    history) as JSONL, oldest first, in the DB record shape."""
    if path is None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = os.path.join(state_dir(), "export-%s.jsonl" % stamp)
    rows = conn.execute(
        "SELECT * FROM records ORDER BY ts ASC, id ASC").fetchall()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(_row_to_record(row),
                                ensure_ascii=False) + "\n")
    return {"path": path, "count": len(rows)}


# ---------------------------------------------------------------- provops
#
# The provenance operations language (PANEL-STANDARD SOM-DOC-11033
# Part 3.2, built SOM-DOC-11037): pull / replay / audit / validate
# over provenance fields only — kind, surface (body.surface),
# source, thread (body.thread / body.threadKey), id, supersedes —
# plus a ts window. NOT a content query language: no full-text
# predicates, no joins over body prose (mem-search owns words).
#
# Every op runs against a snapshot taken at a stated watermark, so
# the receipt the op writes about itself never invalidates its own
# result. Every result names its set by count + digest before any
# record is shown, classifies every candidate into exactly one
# flow port (kept / superseded / decayed / blocked — the flows
# presentation of 11033 Part 3.3), and states the conservation
# line: in = kept + superseded + decayed + blocked. Every op
# receipts itself as a record — kind `panel`, body.provop — through
# mem-add's one write path (add_record). Provops never writes
# anything else: audit reports and never repairs; a repair is a
# new record by the element that owns the fact.

PROVOP_FIELDS = ("kind", "surface", "source", "thread", "id",
                 "supersedes")
PROVOP_SOURCE = "somacomarchy.imbuuid-mem"
# Audit receipts carry the id list they audited so the next audit
# can prove no history was silently lost; bounded so a receipt
# stays a receipt, not a second copy of the store.
_AUDIT_IDS_CARRIED = 5000

REPLAY_LIMIT = (
    "replay re-reads and re-derives receipts; it does not "
    "re-execute anything — a ran action stays ran, a served "
    "answer stays served. It proves the chain of evidence is "
    "coherent, never that the world would happen again.")


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"))


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def record_digest(record):
    return _sha(_canonical(record))


def set_digest(records):
    """A set is named by count + this digest: sha256 over the
    sorted per-record digests, so the digest is sensitive to the
    set's membership AND each record's content."""
    return _sha("\n".join(sorted(record_digest(r) for r in records)))


def _raw_records(conn):
    """Every record, oldest first, with the raw body string kept
    beside the parsed one — validate/audit must be able to see a
    body that does not parse as a JSON object, which the normal
    record read deliberately coerces away."""
    rows = conn.execute(
        "SELECT * FROM records ORDER BY ts ASC, id ASC").fetchall()
    out = []
    for row in rows:
        rec = _row_to_record(row)
        raw = row["body"]
        ok = False
        if isinstance(raw, str):
            try:
                ok = isinstance(json.loads(raw), dict)
            except ValueError:
                ok = False
        rec["_body_raw_ok"] = ok
        out.append(rec)
    return out


def _snapshot(conn):
    records = _raw_records(conn)
    ids = sorted(r["id"] for r in records)
    watermark = {
        "records": len(records),
        "maxTs": max((r["ts"] for r in records), default=None),
        "idsDigest": _sha("\n".join(ids)),
    }
    return records, watermark


def _matches(rec, selectors):
    body = rec.get("body") if isinstance(rec.get("body"), dict) else {}
    for field, want in selectors.items():
        if field == "kind":
            have = rec["kind"]
        elif field == "source":
            have = rec["source"]
        elif field == "id":
            have = rec["id"]
        elif field == "supersedes":
            have = rec["supersedes"]
        elif field == "surface":
            have = body.get("surface")
        elif field == "thread":
            have = body.get("thread") or body.get("threadKey")
        else:
            raise MemError("provops: unknown selector field %r "
                           "(provenance fields: %s)"
                           % (field, ", ".join(PROVOP_FIELDS)))
        if have != want:
            return False
    return True


def _in_window(rec, since, until):
    if since is None and until is None:
        return True
    parsed = _parse_ts(rec["ts"])
    if parsed is None:
        return False
    if since is not None and parsed < since:
        return False
    if until is not None and parsed > until:
        return False
    return True


def _envelope_failures(rec, kind_names):
    """Envelope conformance for one record: the fields every
    record must carry, named one by one. Returns failure strings;
    an empty list conforms."""
    fails = []
    if not isinstance(rec.get("id"), str) or not rec["id"]:
        fails.append("id: missing or not a string")
    if rec.get("idStatus") != "PROVISIONAL":
        fails.append("idStatus: %r, not 'PROVISIONAL'"
                     % rec.get("idStatus"))
    if not isinstance(rec.get("kind"), str) or not rec["kind"]:
        fails.append("kind: missing or not a string")
    elif kind_names is not None and rec["kind"] not in kind_names:
        fails.append("kind: %r is not in the registry" % rec["kind"])
    if _parse_ts(rec.get("ts") or "") is None:
        fails.append("ts: %r does not parse" % rec.get("ts"))
    if not isinstance(rec.get("source"), str) or not rec["source"]:
        fails.append("source: missing or empty")
    if not isinstance(rec.get("summary"), str):
        fails.append("summary: not a string")
    if not rec.get("_body_raw_ok", True):
        fails.append("body: not a JSON object")
    sup = rec.get("supersedes")
    if sup is not None and not isinstance(sup, str):
        fails.append("supersedes: not a string or null")
    return fails


def _decision_failures(dec):
    """The declared shape of a decision receipt (11029 §9):
    body.decision {class, options, choice, confidence,
    distribution, backend, cacheKey, contextDigest}."""
    fails = []
    if not isinstance(dec, dict):
        return ["body.decision: not an object"]
    if not isinstance(dec.get("class"), str) or not dec.get("class"):
        fails.append("body.decision.class: missing")
    options = dec.get("options")
    if not isinstance(options, list) or not options:
        fails.append("body.decision.options: missing or empty")
        options = []
    option_ids = [o.get("id") for o in options if isinstance(o, dict)]
    choice = dec.get("choice")
    if choice is not None and option_ids and choice not in option_ids:
        fails.append("body.decision.choice: %r is not one of the "
                     "option ids" % choice)
    if choice is None:
        fails.append("body.decision.choice: missing")
    if not isinstance(dec.get("backend"), str) or not dec.get("backend"):
        fails.append("body.decision.backend: missing")
    conf = dec.get("confidence")
    if conf is not None and not (isinstance(conf, (int, float))
                                 and 0.0 <= conf <= 1.0):
        fails.append("body.decision.confidence: %r outside 0..1" % conf)
    return fails


def _action_failures(act):
    """The declared shape of an action receipt (11030):
    body.action {verb, argsDigest, gate, exit, ranFor}."""
    fails = []
    if not isinstance(act, dict):
        return ["body.action: not an object"]
    if not isinstance(act.get("verb"), str) or not act.get("verb"):
        fails.append("body.action.verb: missing")
    if "argsDigest" in act and not isinstance(act.get("argsDigest"), str):
        fails.append("body.action.argsDigest: not a string")
    if "exit" in act and act["exit"] is not None \
            and not isinstance(act["exit"], int):
        fails.append("body.action.exit: not an integer or null")
    return fails


def _body_shape_failures(rec):
    """A record against its kind's declared body shape: the
    generic envelope (checked separately) plus the shapes the
    contracts declare for the bodies a record may carry —
    body.decision, body.action, and the conversation surface."""
    fails = []
    body = rec.get("body")
    if not isinstance(body, dict):
        return fails  # the envelope check names this
    if "decision" in body:
        fails.extend(_decision_failures(body["decision"]))
    if "action" in body:
        fails.extend(_action_failures(body["action"]))
    if rec.get("kind") == "conversation" and "surface" in body \
            and not isinstance(body.get("surface"), str):
        fails.append("body.surface: not a string")
    if "provop" in body and not isinstance(body.get("provop"), dict):
        fails.append("body.provop: not an object")
    return fails


def decision_cache_key(dec):
    """The 11029 derivation: sha256 over class, the sorted
    option id=description pairs, the context digest, and the
    backend id. Replay recomputes this from the record's own
    fields and compares it to the record's carried cacheKey."""
    options = dec.get("options") or []
    pairs = sorted("%s=%s" % (o.get("id", ""), o.get("description", ""))
                   for o in options if isinstance(o, dict))
    material = "\n".join([dec.get("class", "")] + pairs +
                         [dec.get("contextDigest", ""),
                          dec.get("backend", "")])
    return _sha(material)


def _classify(rec, superseded_set, since, until, blocked_reasons):
    """One candidate, exactly one port (11033 §3.3). Blocked
    outranks decayed outranks superseded outranks kept: a record
    that fails the gate is a finding whatever else is true of
    it; a record outside the window decayed whatever its
    supersede state."""
    if blocked_reasons:
        return "blocked"
    if not _in_window(rec, since, until):
        return "decayed"
    if rec["id"] in superseded_set:
        return "superseded"
    return "kept"


def _provop_receipt(conn, op, args_digest, result, extra_body=None):
    body = {"surface": "imbuuid-mem",
            "provop": {"op": op,
                       "argsDigest": args_digest,
                       "setCount": result["set"]["count"],
                       "setDigest": result["set"]["digest"],
                       "verdict": result["verdict"],
                       "watermark": result["watermark"]}}
    if extra_body:
        body["provop"].update(extra_body)
    rec = add_record(conn, kind="panel", source=PROVOP_SOURCE,
                     summary="provop %s — %s" % (op, result["verdict"]),
                     body=body)
    return {"id": rec["id"]}


def _finish(conn, op, args, args_digest, candidates, ports, verdict,
            lines, extra_result=None, receipt_extra=None):
    counts = {"kept": 0, "superseded": 0, "decayed": 0, "blocked": 0}
    for port in ports.values():
        counts[port] += 1
    clean = [{k: v for k, v in r.items() if not k.startswith("_")}
             for r in candidates]
    result = {
        "op": op,
        "args": args,
        "argsDigest": args_digest,
        "watermark": None,  # filled by caller via _run wrapper
        "set": {"count": len(candidates),
                "digest": set_digest(clean)},
        "ports": counts,
        "conservation": {
            "in": len(candidates),
            "accounted": sum(counts.values()),
            "balanced": sum(counts.values()) == len(candidates),
        },
        "verdict": verdict,
        "lines": lines,
    }
    if extra_result:
        result.update(extra_result)
    return result


def _args_digest(op, selectors, since, until, limit):
    return _sha(_canonical({
        "op": op, "selectors": selectors,
        "since": since.isoformat() if since else None,
        "until": until.isoformat() if until else None,
        "limit": limit}))


def _parse_window(since_text, until_text):
    since = _parse_ts(since_text) if since_text else None
    until = _parse_ts(until_text) if until_text else None
    if since_text and since is None:
        raise MemError("provops: --since %r does not parse" % since_text)
    if until_text and until is None:
        raise MemError("provops: --until %r does not parse" % until_text)
    return since, until


def prov_pull(conn, selectors=None, since_text=None, until_text=None,
              limit=200):
    """pull — the exact set a selector names (E3 as a verb).
    Selection over typed provenance fields, boundary statable in
    one line, no ranking, no widening."""
    selectors = selectors or {}
    since, until = _parse_window(since_text, until_text)
    records, watermark = _snapshot(conn)
    kinds = {k["name"] for k in list_kinds(conn)}
    gone = superseded_ids(conn)
    candidates = [r for r in records if _matches(r, selectors)]
    ports, lines, shown = {}, [], []
    for rec in candidates:
        fails = _envelope_failures(rec, kinds)
        ports[rec["id"]] = _classify(rec, gone, since, until, fails)
        if len(shown) < limit:
            clean = {k: v for k, v in rec.items()
                     if not k.startswith("_")}
            shown.append(dict(clean, port=ports[rec["id"]]))
    bound = ", ".join("%s=%s" % kv for kv in sorted(selectors.items()))
    verdict = ("exact set: %d record(s) named by %s"
               % (len(candidates), bound or "no selectors (whole store)"))
    if len(shown) < len(candidates):
        lines.append("showing %d of %d records (limit %d); the set "
                     "count and digest cover all of them"
                     % (len(shown), len(candidates), limit))
    args = {"selectors": selectors, "since": since_text,
            "until": until_text, "limit": limit}
    result = _finish(conn, "pull", args,
                     _args_digest("pull", selectors, since, until, limit),
                     candidates, ports, verdict, lines,
                     extra_result={"records": shown})
    result["watermark"] = watermark
    result["receipt"] = _provop_receipt(
        conn, "pull", result["argsDigest"], result)
    return result


def prov_replay(conn, selectors=None, since_text=None, until_text=None,
                limit=500):
    """replay — re-walk one thread's records in ts order and
    re-derive what each receipt claims (a decision's cache key,
    an action's args digest and ranFor linkage), checking the
    derivation against the record. It does NOT re-execute
    anything; see REPLAY_LIMIT."""
    selectors = selectors or {}
    if "thread" not in selectors:
        raise MemError("mem-replay: a thread selector is required "
                       "(thread=<thread id>) — replay walks one "
                       "thread, not the store")
    since, until = _parse_window(since_text, until_text)
    records, watermark = _snapshot(conn)
    kinds = {k["name"] for k in list_kinds(conn)}
    gone = superseded_ids(conn)
    thread = [r for r in records if _matches(r, selectors)]
    thread.sort(key=lambda r: (r["ts"], r["id"]))
    by_id = {r["id"]: r for r in records}
    ports, lines = {}, []
    verified = 0
    for rec in thread:
        body = rec.get("body") if isinstance(rec.get("body"), dict) \
            else {}
        reasons = list(_envelope_failures(rec, kinds))
        notes = []
        dec = body.get("decision")
        if isinstance(dec, dict):
            shape = _decision_failures(dec)
            reasons.extend(shape)
            carried = dec.get("cacheKey")
            if carried:
                derived = decision_cache_key(dec)
                if derived == carried:
                    notes.append("decision %s: cache key re-derived, "
                                 "matches" % dec.get("class"))
                    verified += 1
                else:
                    reasons.append(
                        "body.decision.cacheKey: carried %s…, "
                        "re-derived %s… — the derivation does not "
                        "reproduce the record"
                        % (carried[:12], derived[:12]))
            else:
                notes.append("decision %s: no cacheKey carried — "
                             "nothing to re-derive"
                             % dec.get("class"))
        act = body.get("action")
        if isinstance(act, dict):
            reasons.extend(_action_failures(act))
            if "args" in act and act.get("argsDigest"):
                derived = _sha(_canonical(act["args"]))
                if derived == act["argsDigest"]:
                    notes.append("action %s: args digest re-derived, "
                                 "matches" % act.get("verb"))
                    verified += 1
                else:
                    reasons.append(
                        "body.action.argsDigest: carried %s…, "
                        "re-derived %s…"
                        % (str(act["argsDigest"])[:12], derived[:12]))
            ran_for = act.get("ranFor")
            if ran_for:
                if ran_for in by_id:
                    notes.append("action %s: ranFor %s… resolves in "
                                 "the store"
                                 % (act.get("verb"), str(ran_for)[:12]))
                else:
                    reasons.append(
                        "body.action.ranFor: %r does not resolve to "
                        "a record in the store" % ran_for)
        port = _classify(rec, gone, since, until, reasons)
        ports[rec["id"]] = port
        head = "%s · %s · %s" % (rec["ts"], rec["kind"], rec["id"][:12] + "…")
        if port == "blocked":
            lines.append("%s — BLOCKED: %s" % (head, "; ".join(reasons)))
        elif notes:
            lines.append("%s — %s" % (head, "; ".join(notes)))
        else:
            lines.append("%s — evidence only, no derivation carried"
                         % head)
    blocked = sum(1 for p in ports.values() if p == "blocked")
    verdict = ("chain coherent: %d derivation(s) re-derived and "
               "matching, 0 blocked" % verified) if blocked == 0 else \
        ("chain incoherent: %d record(s) failed re-derivation"
         % blocked)
    args = {"selectors": selectors, "since": since_text,
            "until": until_text, "limit": limit}
    result = _finish(conn, "replay", args,
                     _args_digest("replay", selectors, since, until,
                                  limit),
                     thread, ports, verdict, lines,
                     extra_result={"limit": REPLAY_LIMIT,
                                   "verified": verified})
    result["watermark"] = watermark
    result["receipt"] = _provop_receipt(
        conn, "replay", result["argsDigest"], result)
    return result


def prov_audit(conn, selectors=None, since_text=None, until_text=None,
               limit=200):
    """audit — integrity over a set (default the whole store):
    id uniqueness, supersedes targets exist, no self-supersede,
    no cycles, kinds registered, envelope conformance, and the
    append-only proof against the last audit's receipted id set.
    Audit reports; it never repairs."""
    selectors = selectors or {}
    since, until = _parse_window(since_text, until_text)
    records, watermark = _snapshot(conn)
    kinds = {k["name"] for k in list_kinds(conn)}
    gone = superseded_ids(conn)
    by_id = {}
    dup_ids = set()
    for rec in records:
        if rec["id"] in by_id:
            dup_ids.add(rec["id"])
        by_id.setdefault(rec["id"], rec)
    candidates = [r for r in records if _matches(r, selectors)]
    in_store = set(by_id)
    findings = []
    if dup_ids:
        findings.append("duplicate id(s) in the store: %s"
                        % ", ".join(sorted(dup_ids)))
    ports = {}
    for rec in candidates:
        reasons = list(_envelope_failures(rec, kinds))
        sup = rec.get("supersedes")
        if sup is not None:
            if sup == rec["id"]:
                reasons.append("supersedes: a record supersedes itself")
            elif sup not in in_store:
                reasons.append("supersedes: target %r is not in the "
                               "store (dangling)" % sup)
            else:
                # Cycle walk: follow the chain; meeting this record
                # again means the chain loops.
                seen, cur, steps = {rec["id"]}, sup, 0
                while cur is not None and steps <= len(records) + 1:
                    if cur in seen:
                        reasons.append("supersedes: cycle through %r"
                                       % rec["id"])
                        break
                    seen.add(cur)
                    nxt = by_id.get(cur)
                    cur = nxt.get("supersedes") if nxt else None
                    steps += 1
        ports[rec["id"]] = _classify(rec, gone, since, until, reasons)
        if ports[rec["id"]] == "blocked":
            findings.append("%s — %s" % (rec["id"], "; ".join(reasons)))
    # Append-only proof: the last audit receipt (inside this
    # snapshot) carried the ids it audited; every one must still
    # be present. A missing id is silent history loss, named.
    prior = None
    for rec in records:
        body = rec.get("body") if isinstance(rec.get("body"), dict) \
            else {}
        prov = body.get("provop")
        if isinstance(prov, dict) and prov.get("op") == "audit" \
                and isinstance(prov.get("historyIds"), list):
            if prior is None or rec["ts"] >= prior["ts"]:
                prior = {"ts": rec["ts"], "ids": prov["historyIds"]}
    if prior is not None:
        missing = [i for i in prior["ids"] if i not in in_store]
        for mid in missing:
            findings.append(
                "history loss: record %s was present at the last "
                "audit (%s) and is gone now — the store is "
                "append-only, so a disappearance is a finding, "
                "never an edit" % (mid, prior["ts"]))
    blocked = sum(1 for p in ports.values() if p == "blocked")
    verdict = "integrity holds" if not findings else \
        "integrity findings: %d" % len(findings)
    args = {"selectors": selectors, "since": since_text,
            "until": until_text, "limit": limit}
    history_ids = sorted(in_store)
    receipt_extra = {
        "historyIds": history_ids[:_AUDIT_IDS_CARRIED],
        "historyCount": len(history_ids),
        "historyIdsTruncated": len(history_ids) > _AUDIT_IDS_CARRIED,
    }
    result = _finish(conn, "audit", args,
                     _args_digest("audit", selectors, since, until,
                                  limit),
                     candidates, ports, verdict, findings[:limit],
                     extra_result={"findings": len(findings)})
    result["watermark"] = watermark
    result["receipt"] = _provop_receipt(
        conn, "audit", result["argsDigest"], result,
        extra_body=receipt_extra)
    return result


def prov_validate(conn, selectors=None, since_text=None,
                  until_text=None, limit=500):
    """validate — one record, or a pulled set, against the
    envelope schema and its kind's declared body shape. Verdict
    per record: conforms, or fails with the field named."""
    selectors = selectors or {}
    since, until = _parse_window(since_text, until_text)
    records, watermark = _snapshot(conn)
    kinds = {k["name"] for k in list_kinds(conn)}
    gone = superseded_ids(conn)
    candidates = [r for r in records if _matches(r, selectors)]
    ports, lines, results = {}, [], []
    for rec in candidates:
        reasons = _envelope_failures(rec, kinds) \
            + _body_shape_failures(rec)
        ports[rec["id"]] = _classify(rec, gone, since, until, reasons)
        ok = ports[rec["id"]] != "blocked"
        results.append({"id": rec["id"], "ok": ok, "failures": reasons})
        if len(lines) < limit:
            lines.append("%s — %s" % (
                rec["id"],
                "conforms" if ok else "FAILS: " + "; ".join(reasons)))
    bad = sum(1 for r in results if not r["ok"])
    verdict = ("all %d record(s) conform" % len(candidates)) \
        if bad == 0 else ("%d of %d record(s) fail validation"
                          % (bad, len(candidates)))
    args = {"selectors": selectors, "since": since_text,
            "until": until_text, "limit": limit}
    result = _finish(conn, "validate", args,
                     _args_digest("validate", selectors, since, until,
                                  limit),
                     candidates, ports, verdict, lines,
                     extra_result={"results": results})
    result["watermark"] = watermark
    result["receipt"] = _provop_receipt(
        conn, "validate", result["argsDigest"], result)
    return result


PROVOPS = {"pull": prov_pull, "replay": prov_replay,
           "audit": prov_audit, "validate": prov_validate}
