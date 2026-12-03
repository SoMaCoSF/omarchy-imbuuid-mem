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

## v0.2.0 — the provenance workbench (SOM-DOC-11037)

Conformance wave 1 of the fleet rollout (founder tap
2026-12-02 17:59 PT), per the design in SOM-DOC-11033 Part 3
and the Panel Standard's tab / State / Docs / Update clauses.
Stamp SOM-DOC-11037 pre-assigned by Prime, verified free and
recorded in ~/workspace/STAMP-LEDGER.md in the same act. Local
only — no push, no repo change, no device touched.

```mermaid
flowchart LR
  SEL["selectors<br/>kind · surface · source<br/>thread · id · supersedes + window"] --> GATE{"envelope gate"}
  GATE -->|live| KEPT["kept"]
  GATE -->|replaced| SUP["superseded"]
  GATE -->|outside window| DEC["decayed"]
  GATE -->|fails the gate| BLK["blocked"]
  KEPT --> CONS["conservation line<br/>in = kept + superseded + decayed + blocked"]
  SUP --> CONS
  DEC --> CONS
  BLK --> CONS
  CONS --> REC["self-receipt<br/>kind: panel · body.provop"]
```

### Provops (bin/mem-pull, mem-replay, mem-audit, mem-validate)

The engine lives in `bin/memlib.py` (prov_pull / prov_replay /
prov_audit / prov_validate over one shared runner); the four
bins share `bin/_provop_cli.py`. Selectors cover provenance
fields only; an unknown field is a named refusal. Every result
carries `{op, args, argsDigest, watermark, set {count, digest},
ports, conservation, verdict, lines}`; the set digest is
sha256 over the sorted per-record canonical digests, computed
over the records as presented (internal bookkeeping keys
stripped) so any holder of the records can recompute it.

- **pull** — exact-set selection; shown records capped by
  --limit with the cap stated; the set count and digest always
  cover the whole set.
- **replay** — requires a thread selector; re-derives decision
  cache keys (the SOM-DOC-11029 derivation), action args
  digests, and ranFor linkage; the result carries the limit on
  its face: it re-reads and re-derives receipts, it does not
  re-execute the world.
- **audit** — duplicate ids, dangling / self / cyclic
  supersedes, registry + envelope conformance, and a
  history-loss check against the previous audit receipt's id
  set (missing ids named). Reports only; a repair is a new
  record by the owning element.
- **validate** — per-record verdicts against the envelope plus
  the declared decision/action body shapes; failures name the
  field.

**Receipt kind: `panel`** (body.provop {op, argsDigest,
setCount, setDigest, verdict, watermark}; audit receipts also
carry the bounded id history the loss check reads). This is
the 11033 design's stated default for its open decision #2 —
implemented as the default, flagged here as not yet a founder
ruling. Every op snapshots its watermark before running and
receipts after, so its own receipt never invalidates its
result.

One correctness fix landed with the round: `_finish` now
computes the set digest over the records with internal keys
stripped — as first written it digested the raw rows carrying
the `_body_raw_ok` bookkeeping flag, which no outside verifier
could have reproduced from the records themselves.

### Panel — five tabs (Panel.qml, Probe.qml)

- **Log** — the v0.1.0 home view, behavior preserved: database
  card (with the import-bridge state from the probe), kinds
  registry, recent records.
- **DB View** — the exact-set pull as the primary gesture
  (selector fields + window, set line, port-marked records);
  keyword search below it, labeled as a content ranking that
  cannot state a set's boundary.
- **Provenance** — the four ops with selector fields; results
  rendered as the flow (set line, port line, conservation line
  as the verdict spine, verdict, replay's limit note, lines,
  and the run's own receipt id).
- **State** — the standard's reference implementation:
  identity + version, the Update group, store health,
  footprint (state dir, DB bytes, backups), records by kind,
  last verdicts (from the probe's new `verdicts` field), and
  the settings group. `mem-probe` gained `plugin`, `verdicts`,
  `footprint`, and `import` fields; the original fields are
  unchanged.
- **Docs** — README / BUILD / LEANN-DESIGN read in-panel from
  the shipped files via `bin/mem-doc` (whitelist); plain-text
  rendering, stated on the tab's face per DC3.

The active tab is a panel setting (`activeTab`, persisted by
`bin/mem-state`; the panel reopens where it was left). One
existing test's defaults assertion was updated for the new key
— the only change to the v0.1.0 suite's expectations.

### Update button (C1, SOM-DOC-11016)

`bin/memupdate.py` + `bin/mem-update-check` / `bin/mem-update`
/ `bin/mem-restart`, shaped on the RYD implementation: one
component (`plugin`), raw manifest fetch primary (graded),
git ls-remote ancestry fallback; states exactly current /
available / ahead / unknown-with-reason. Apply: lock →
check → clone the plugin's own repo into the state dir →
verify clone manifest id and version agreement → snapshot the
installed tree into the state dir's `backups/<ts>` (never the
plugins dir) → copy → receipt as a kind `panel` record
(body.update). The panel's Update button enables only on
`available`; an ahead build is stated, never overwritten.

### Tests

`python3 -m unittest discover -s tests` on final bytes:
**50 tests, all passing** — the v0.1.0 suite's 29 (one
defaults assertion updated for `activeTab`), 14 new provops
tests (seeded fixture store: pull exactness incl. the
surface=forma selection and an independently recomputed set
digest, window decay, replay of a decision+action chain, a
tampered cache key blocked, audit on a clean store, planted
dangling supersedes + unregistered kind + supersedes cycle
named, history loss named, validate conformance and field-
named refusals, every op's self-receipt asserted, the bins as
subprocesses), and 7 update tests (the four check states via a
file:// manifest, version compare, and the apply end-to-end
against a fake installed copy + a local git repo: verdict
line last, snapshot in the state backups, receipt record,
second run already-current, ahead refusal leaving the tree
byte-untouched).

### Honest remainders (v0.2.0)

- QML rendering UNVERIFIED — no QML runtime on this VM; the
  panel check is delimiter balance (Panel.qml 262/262 braces,
  355/355 parens, 22/22 brackets) plus the probe/verb layer
  exercised headless. First device open is the acceptance.
- The update check's primary source is the published repo's
  manifest; until v0.2.0 is pushed, a device check reads this
  build as `ahead` — by design, and the panel states it
  rather than offering an install.
- Provop receipts ride kind `panel`, so audit and validate
  candidate sets include prior receipts — by design; they are
  history, and the watermark discipline keeps each run's own
  receipt out of its own result.
- The receipt-kind choice (kind `panel` vs a dedicated
  `provenance` kind) remains the founder's open decision #2
  from 11033; this build implements the design's default.

## Container registration — v0.2.1 (2026-12-03, SOM-DOC-11054/11056)

The panel now carries a `chat-surface.json` registration and a
`Content.qml`, so the container can host it. Surface name
`memory` (the name SOM-DOC-11018 gives this surface),
displayName Memory. The container section declares content
`Content.qml`, capabilities detach + duplicate + artifacts,
the full SOM-DOC-11058 key map (15 keys), and one artifact:
Exports (`export-*.jsonl` in this panel's state dir, stateKey
`imbuuid-mem` — the files `bin/mem-export` writes). The store
file itself (`mem.db`) is deliberately not an artifact: it is
opened through the mem verbs, never handed out as a file.

No chat fields, deliberately. This surface is the fleet's
persistence layer, not a chat host (SOM-DOC-11018 §4: "NOT a
host — it is the persistence layer"). §5's optional `memory`
surface (adapter = `mem-context` itself) is NOT declared:
the conversation hub's adapter runner calls a routed adapter
with no arguments, and `mem-context` is retrieval — with no
query it answers an empty block, so the routed call could
never yield one. What `mem-context` actually does for the
fleet — the hub's memory leg on every surface — is already
wired in `bin/conversation-ask` and is unchanged. A routed
memory adapter rides a query-less adapter shape if one is
ever specced.

The contained seat renders the store's standing from the
panel's own probe (counts live/superseded, the kind registry,
the recent records' summaries, the retrieval budget) and
carries no act: the workbench (Log / DB View / Provenance
with the provops verbs) stays in the standalone panel in v1.
QML rendering UNVERIFIED until the box.

## QML load gate — v0.2.2 (2026-12-03)

- **The gate (fleet law).** Founder order, 2026-12-03
  ~04:28 PT: every panel ships with a load gate, after
  somacomarchy.forma's panel failed to launch on the
  founder's box for a type-mismatched QML initializer no
  structural test could see (forma 0.4.3 proved the
  pattern). `tests/qml_load_gate.py` loads Panel.qml, Service.qml and Content.qml
  under a real Qt6 runtime — the fleet qml-rig's venv,
  stubs and registered types, the surfaces' own processes
  running against a fixture HOME — captures every Qt
  warning, and fails on any invalid-assignment warning
  or any surface that errors or fails to create.
  `tests/test_mem_qml_gate.py` drives it from the suite (stated
  skip when no rig is reachable, the fleet discipline).
- **Result.** First run on the v0.2.1 bytes: PASS —
  all three surfaces created, zero component errors,
  zero invalid assignments, no warnings beyond the rig
  stub's own notices. No defect found; no QML changed.
- **Grades, honestly.** Suite tally in the ship record.
  The gate proves the surfaces INSTANTIATE under a real
  Qt runtime; layout, look and feel on the device remain
  the founder's box grade, as every wave before.
