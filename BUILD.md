<!-- SOM-DOC-11009-v1.0.0 -->
<!-- Ghost Catalog: SOM-DOC-11009 | imbuuid-mem plugin somacomarchy.imbuuid-mem, build record | SoMaCoSF -->

# imbuuid-mem — build record

Founder directive, 2026-12-02 12:45 PT: with a first surface
that can install the model and talk to it, build the memory
piece — "create the memory db", contextualize the conversation,
and add the elements of the stack to it, extensible in any
direction. Stamp SOM-DOC-11009 pre-assigned by Prime and
recorded in ~/workspace/STAMP-LEDGER.md before dispatch.

## What was built

A new plugin, `somacomarchy.imbuuid-mem`, at
`~/workspace/omarchy-plugin/imbuuid-mem/`, following the estate
plugin conventions of the conversation panel (manifest shape,
panel shell contract with open/close and an owned
FloatingWindow, probe-as-JSON pattern, ui-state persistence
pattern, Python logic tests). It is the stack's memory layer:
one typed, append-only store that every element writes to and
reads from, plus the retrieval that contextualizes conversation
asks.

```mermaid
flowchart LR
  subgraph Writers["Stack elements (writers)"]
    CONV["Conversation panel"]
    SPAWN["Spawn bridge"]
    TRACE["Traces"]
    RYD["RYD"]
    THEME["Imbue theme"]
    FUTURE["Elements not yet named<br/>(register a kind, write)"]
  end
  ADD["bin/mem-add<br/>(the only write verb)"]
  DB[("mem.db — SQLite<br/>records + kinds registry<br/>append-only")]
  KIND["bin/mem-kind<br/>registry: conversation, spawn,<br/>trace, panel, note + added kinds"]
  SEARCH["bin/mem-search<br/>BM25-style + recency<br/>no model calls"]
  CONTEXT["bin/mem-context<br/>bounded block, budget =<br/>mem panel's settings"]
  ASK["conversation-ask<br/>(somacomarchy.conversation)"]
  SRV["tesserax server<br/>127.0.0.1:port"]
  IMPORT["bin/mem-import<br/>shared mem.jsonl, by id"]
  PANEL["Panel.qml<br/>state, kinds, recent,<br/>search, settings, export"]

  Writers --> ADD --> DB
  KIND --> DB
  IMPORT --> DB
  DB --> SEARCH
  DB --> CONTEXT
  CONTEXT -->|"system message,<br/>when present"| ASK
  ASK -->|"history + context + prompt"| SRV
  DB --> PANEL
  PANEL --> KIND
  PANEL --> SEARCH
```

## Schema, as built

SQLite at `~/.local/state/omarchy/imbuuid-mem/mem.db` (state
dir override `$IMBUUID_MEM_STATE_DIR`), created by the plugin
on first open — schema and seeded registry included, no hand
setup:

```sql
CREATE TABLE records (
  id         TEXT PRIMARY KEY,          -- PROVISIONAL IMBUUID
  kind       TEXT NOT NULL,             -- registry-typed
  ts         TEXT NOT NULL,             -- ISO 8601, local tz
  source     TEXT NOT NULL,             -- which element wrote it
  summary    TEXT NOT NULL,
  body       TEXT NOT NULL DEFAULT '{}',-- JSON object
  supersedes TEXT REFERENCES records(id)-- correction pointer
);
CREATE TABLE kinds (
  name        TEXT PRIMARY KEY,         -- lowercase slug
  description TEXT NOT NULL DEFAULT '',
  added_ts    TEXT NOT NULL
);
-- indexes on records(kind), records(ts)
```

- **Append-only, enforced in the API layer:** `memlib` exposes
  exactly one record write (`add_record`); no update or delete
  function exists (a test asserts their absence). A correction
  is a new record with `supersedes` set; the target must exist.
  Superseded records stay in the store, are marked in
  `mem-tail`, counted in `mem-stats`, and are excluded from
  search/context by default (`--include-superseded` overrides).
  The doctrine converges with the mem0 harvest (SOM record
  2026-10-17): ADD-only writes, history never rewritten.
- **ID discipline:** ids are minted exactly as the conversation
  harness mints them (UUID shape, version nibble 8, variant
  8/9/a/b, from os.urandom) and every record carries
  `idStatus: "PROVISIONAL"`. They key this local store only;
  minting stays gated.
- **Kind registry:** seeded with conversation, spawn, trace,
  panel, note. The registry is a table, not schema: `mem-kind
  add <slug> [description]` (or the panel's Register control)
  makes a new kind writable immediately, no migration.
  `mem-add` refuses unregistered kinds and names the route.

## API verbs (bin/, JSON out)

`mem-add` (the only writer), `mem-tail`, `mem-search`,
`mem-context`, `mem-stats`, `mem-kind list|add`, `mem-import`,
`mem-export`, `mem-probe` (the panel's one-JSON status), and
`mem-state` (this panel's settings store). Operational failures
print `{"error": "..."}` with the real reason and exit 1; usage
errors exit 2. Retrieval is deterministic — BM25-style keyword
scoring (k1 1.5, b 0.75, log idf) over summary+body plus a small
recency term `0.1/(1+age_days)` — with **no model calls**.

`mem-context` returns `{block, count, chars, ids, budget}`: the
top-K matches formatted as one bounded block. Budget and K
default to **this panel's settings** (`contextBudget` 4000
chars, `contextTopK` 5, panel spin controls persisted by
`bin/mem-state`); `--budget`/`--top-k` override per call.

## Conversation integration, as wired

`somacomarchy.conversation`'s `bin/conversation-ask` was edited
(pre-edit backup: `bin/conversation-ask.bk-11009`):

- Before each ask it runs `mem-context -- <prompt>` (10 s
  timeout) and prepends a non-empty block as a `system` message
  ahead of the thread history and the prompt.
- **Mechanism for the budget:** the ask owns no context
  settings. `mem-context` applies the mem panel's persisted
  settings itself, so the mem panel's controls govern every
  caller and there is no cross-plugin settings file.
- **Discovery:** `$IMBUUID_MEM_CONTEXT`, then the sibling
  plugin dir (`../somacomarchy.imbuuid-mem/bin/mem-context`
  relative to the ask script), then PATH. A set-but-invalid
  override means absent, not a fallthrough.
- **Graceful, never silent:** the ask's `meta` event now always
  carries `context: {injected, records, reason?}` — injected
  with a record count, or not injected with the reason
  ("imbuuid-mem not present" / "no memory matched this ask" /
  the failure). Absence never fails the ask; there is no hard
  dependency in either direction (this plugin never imports the
  conversation plugin; the ask shells out to a verb).

## Import

`mem-import [path]` (default: the shared log at
`$TESSERA_STATE_DIR/mem.jsonl`) ingests the harness history
per-line tolerant: records keep their ids, dedupe is by id
(a second run imports 0), kind `ask` maps to `conversation`,
`source` is the record body's `surface` when it names one (else
`mem.jsonl`), and unknown kinds are registered on import — the
one auto-register path, since a migration must not strand
history behind the registry. Corrupt lines are counted in the
result, never fatal.

## Panel

`Panel.qml` shows: DB path and totals (live / superseded /
all), the kind registry with per-kind counts plus a Register
control, the 8 most recent records (superseded marked), a
search box running the same retrieval asks use, the context
budget and records settings as spin controls, and Import /
Export buttons. Settings persist via `bin/mem-state`; a corrupt
state file is preserved aside, never wiped. Every edit is a
panel control — no file editing anywhere in this build
(founder's panel-editing law).

## Tests

- imbuuid-mem: `python3 -m unittest discover -s tests` —
  **29 tests, all passing** (this VM, Python 3.12): store
  creation + seeded registry; PROVISIONAL id shape; append-only
  enforcement (no update/delete verbs exist; duplicate ids and
  dangling supersedes refused); unknown-kind refusal naming the
  route; supersede chains across tail/stats/search; registry
  growth without migration; search ranking sanity (strong match
  beats weak, body text searchable, no-match empty, empty query
  = most recent); context bounding (chars ≤ budget, count ≤ K,
  settings-supplied defaults); import (mapping, dedupe,
  tolerance, missing file, default path); export shape; every
  bin script as a subprocess; state round-trip, clamps and
  corrupt-file preservation.
- conversation-panel: **25 tests, all passing** — the 22
  pre-existing plus 3 new integration tests against the fake
  tesserax: context injected as a system message with the meta
  event stating count; no-match stated; mem absent stated with
  the ask still completing. (BUILD.md for that plugin says 19;
  the suite on disk carries 22 pre-existing — the count there
  predates later additions. All pass either way.)

## Honest remainders

- **QML device rendering: UNVERIFIED.** No QML runtime or
  linter exists on this VM; the QML follows the estate's panel
  patterns but has never been loaded by the real shell. First
  device run is the acceptance test.
- Retrieval is keyword-only by design (v1): a record that
  shares no token with the query is invisible to search and
  context, however relevant a model might find it. The mem0
  harvest's multi-signal fusion (semantic + BM25 + entity) is
  the named upgrade path, not built here.
- Search loads the full record set into memory to score;
  correct and simple at this store's scale, and the first thing
  to revisit if the DB grows past tens of thousands of records.
- Writers named in the directive (spawn bridge, traces, RYD,
  theme) have their kinds seeded and the verb ready; none of
  them writes yet — that wiring is theirs to make, one
  `mem-add` call each.
- Not pushed, not published, no device touched. The dist zip
  is a local package for Sam's install call. The conversation
  panel's dist zip was rebuilt in the same act so its package
  carries the integration.

## Pointer — LEANN design note (SOM-DOC-11021)

A design note applying LEANN to this layer lives at
`LEANN-DESIGN.md` in this tree (SOM-DOC-11021, 2026-12-02,
DESIGN ONLY — no code, no schema change). In one paragraph:
retrieval gains an optional second lane behind this build's
exact lane — typed selection and keyword scoring run first,
unchanged, and a semantic lane may then re-rank only inside
that governed set (the invariant: semantic ranking can
reorder a governed set, it can never widen it); embeddings
are never stored (recomputed at query time below a stated
scale threshold of ~2,000 ranked records / ~20,000 stored,
and above it a derived index of record ids + neighbour
edges, no vectors, rebuildable and never canonical); today's
store grades BELOW the threshold, so the graph stays design.
The one founder decision the note prepares is the embedding
source — recommended: the tesserax `POST /v1/embeddings`
endpoint with the pinned embeddinggemma-2 recipe (endpoint
EXERCISED per the Tessera FEATURE-MAP, recipe pinned;
device co-residency on the 8 GB box UNVERIFIED) — with a
measured spike specified, not run, to grade the lane before
anything is built.
