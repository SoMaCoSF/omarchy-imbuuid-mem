<!-- SOM-DOC-11021-v1.0.0 -->
<!-- Ghost Catalog: SOM-DOC-11021 | LEANN applied to the imbuuid-mem layer, design note | SoMaCoSF -->

# LEANN on imbuuid-mem — design note

Founder floated 2026-12-02 16:22 PT ("while we are doing
sqlite now — this would be an interesting thing to apply
leann to — the imbuuid mem?"). Witness graded FIT with a
bounded composition. This note makes the design precise.
**DESIGN ONLY: no code, no schema change to mem.db.** The one
decision owed is named in §4 and restated at the close.

Sources, cited where load-bearing: the layer as built
(`BUILD.md`, SOM-DOC-11009); the estate's LEANN placement
(`~/workspace/explorations/codebook-bridge/BRIDGE.md` §4); the
tesserax serve contract as enumerated in
`~/workspace/omarchy-plugin/tessera-panel/docs/FEATURE-MAP.md`.

```mermaid
flowchart TD
  Q["Query<br/>(mem-search / mem-context)"] --> EXACT
  subgraph EXACT["Lane 1 — EXACT (unchanged)"]
    SEL["Typed selection: surface / kind /<br/>thread / supersedes state"]
    KW["Keyword BM25-style + recency<br/>deterministic, no model calls"]
    SEL --> KW
  end
  EXACT --> SET["The governed set<br/>(enumerable, boundary stated)"]
  SET --> DEC{"Semantic lane<br/>enabled + embedder up?"}
  DEC -->|"no / unavailable"| OUT1["Answer in exact-lane order<br/>unavailability stated, never silent"]
  DEC -->|"yes, set at or under threshold"| BF["Brute-force cosine<br/>embeddings recomputed now,<br/>held in memory only"]
  DEC -->|"yes, set over threshold"| GI["Derived graph index<br/>ids + edges, no vectors<br/>shortlist, then recompute exact"]
  BF --> RANK["Re-ranked governed set<br/>+ lane receipt (embedder id, bound, scores)"]
  GI --> RANK
  RANK --> OUT2["Answer: same set,<br/>semantic order"]
```

## 1. Two lanes, one order

Retrieval becomes two lanes, always in this order:

- **Lane 1 — EXACT, unchanged.** Typed selection over the
  fields the records already carry (source/surface, kind,
  thread, supersedes state — schema in BUILD.md §"Schema, as
  built"), then the deterministic keyword + recency scoring
  the layer already runs (BUILD.md §"API verbs": BM25-style,
  k1 1.5 / b 0.75, log idf, recency term, **no model calls**).
  This lane is the provenance pull: its result is an exact set
  with a boundary the caller can state.
- **Lane 2 — SEMANTIC, optional, bounded.** When enabled and
  available, it re-ranks **only the records lane 1 already
  returned**. It has no path to the store. It cannot add a
  record, resurrect a superseded one, or cross a surface.

> **The invariant: semantic ranking can reorder a governed
> set; it can never widen it.**

Why the bound is the design, not a detail: a similarity search
over the whole store leaks across surfaces by construction —
a RYD-surface record and a forma record are neighbours if
their text is close, whatever the caller asked about. Bounded
ranking cannot leak, because the set it ranks was selected by
typed provenance first. The semantic lane is a better order
for a set the exact lane already vouched for, nothing more.
This is also the mem0 harvest's multi-signal fusion
(semantic + BM25 + entity) with the fusion order fixed by the
substrate instead of by score blending: selection first,
signals second.

What the semantic lane is *for*: the keyword blind spot named
in BUILD.md §"Honest remainders" — a record that shares no
token with the query is invisible to lane 1's scoring today,
however relevant. Bounded semantic ranking over the selected
set's *scoring* does not fix invisibility at the selection
step (selection is typed, not textual, so nothing is lost
there); it fixes ranking inside result sets that keyword
scoring orders badly, and — in `mem-context` — which of the
selected records earn the bounded context budget (4000 chars
/ topK 5, BUILD.md §"API verbs").

## 2. Recompute-don't-store, applied to mem

The estate's law (BRIDGE.md §4) is stricter than the LEANN
paper: the paper stores a pruned neighbour graph plus
PQ-compressed approximate embeddings; the estate stores only
the 16-byte UUIDs and the neighbour graph, **no embeddings at
all**, recomputing on demand. Applied here:

- **No vector column in mem.db, ever.** The schema in
  BUILD.md is the whole truth of the store: records and the
  kind registry. Embeddings are a derivation, and derivations
  are never canonical (the same class as GeoHex's derived
  shell assignment, SOM-DOC-10607 via BRIDGE.md §4: derived,
  never stored as truth).
- **At query time (small sets):** embeddings are recomputed
  from record text (summary + body) for the governed set and
  the query, compared, and discarded. Nothing persists.
  Per-session memoization keyed by (record id, hash of the
  text embedded, embedder id) may live in process memory;
  it dies with the process and is never written down.
- **At scale (over the §3 threshold):** a derived index
  artifact may be built beside the store (e.g.
  `mem-graph.json` in the state dir). It holds **record ids,
  neighbour edges (id → id, weight), and build metadata**
  (embedder id, record count and max-ts watermark at build,
  per-record text hash). **It holds no vectors.** It is
  rebuildable from the records at any time; deleting it loses
  nothing but time. It is labeled derived-never-canonical in
  its own header.
- **Invalidation, from append-only:** the store only grows,
  so the index is append-extendable — a new record's edges are
  computed against existing nodes and merged in. A supersedes
  record invalidates only its target's node: the target is
  already excluded from lanes by default (BUILD.md §"Schema,
  as built"), its node and incident edges are dropped from
  the derived artifact, and no other node is touched. A full
  rebuild is triggered only by (a) embedder change — an index
  built by embedder A is never read by embedder B — or
  (b) drift: new-or-invalidated nodes exceeding 20% of the
  built node count since the last build.

The pattern is already exercised in the estate in a
non-weight domain: the Mycelial Graph (SOM-DOC-10530,
BRIDGE.md §4) stored 2,108 B against 102,912 B naive
(48.82×, MEASURED), stored kNN identical to brute force,
TRACE recall@12 = 0.8864 MEASURED — with hash-derived
directions, proving the storage/retrieval shape, not semantic
quality. This design claims the shape, and no recall number
of its own, until the §6 spike measures one.

## 3. The scale threshold, stated honestly

**Threshold: the semantic lane brute-forces. The derived
graph index is not built until the exact lane's result sets
routinely exceed ~2,000 records (or the store passes
~20,000 records, where candidate sets get there on their
own).**

Reasoning, in the open:

- The cost brute force pays is per *ranked* record, not per
  stored record, because lane 1 selects first. Ranking means
  recomputing one short-text embedding per governed record
  (summary + body; records are conversation-scale texts) plus
  one for the query. On the box's GPU class through a small
  embedder that is a milliseconds-class batched operation per
  record; 2,000 records is seconds-class worst case, and
  per-session memoization makes repeat queries near-free.
- The binding constraint is the ask's patience, and it
  already exists as a number: `conversation-ask` gives
  `mem-context` a 10 s timeout (BUILD.md §"Conversation
  integration, as wired"). The threshold is set where
  brute-force recompute could start threatening that budget.
- Below the threshold, the graph's costs are real and its
  benefit is not: an index to build, extend, invalidate, and
  keep honest, buying a recall approximation (the exercised
  pattern measured 0.8864 @12, BRIDGE.md §4) in exchange for
  exactness brute force gives for free at this scale.
- This converges with the build's own scale note (BUILD.md
  §"Honest remainders"): search already loads the full record
  set to score, "correct and simple at this store's scale,"
  first thing to revisit past tens of thousands of records.

**Today's grade: BELOW THRESHOLD, by orders of magnitude.**
The store is a personal memory days old; its test corpus is
fixtures. If the semantic lane is built at all before the
store grows, it is brute-force-inside-the-lane, and the graph
index stays DESIGN. This note does not pretend otherwise.

## 4. The embedding decision — the founder's call

Every semantic result is a function of its embedder, so the
embedder is part of the design, not an implementation
detail. Candidates, graded against the constraints: the box
is an 8 GB RTX 3070 laptop already serving the chat model
(qwen3-0.6b is the plugin default recipe; FEATURE-MAP recipe
table); everything stays loopback, because privacy surfaces
(RYD above all) are built on nothing leaving the machine;
and the embedder must be *nameable* in a receipt (§5).

| Candidate | Grade | Basis |
|---|---|---|
| **A. tesserax `POST /v1/embeddings` with the pinned `embeddinggemma-2` recipe** | **FIT HIGH — recommended** | The endpoint exists on the serve contract and is EXERCISED: it refuses honestly on a generate-only model (live answer "the model does not embed text", FEATURE-MAP §2). The recipe is pinned in the catalogue: `kindlingai/embeddinggemma-2-exlr8-k4@89e1767`, "one vector per text, for search" (FEATURE-MAP recipe table). `--task generate\|embed\|image` is the gate that makes the endpoint real (FEATURE-MAP §5). Embedder id = recipe@pin: exactly receiptable. Same server, same loopback, same supervisor family the fleet already runs. |
| B. A standalone embedder outside tesserax (own sidecar process/runtime) | FIT LOW — fallback only | Nothing in the estate's record exercises one. It adds a second runtime, a second supervisor, and a second update discipline to buy the same vectors A already serves on the existing contract. Viable only if A fails on the device. |
| C. Embeddings derived from the chat model itself (hidden states of the served chat model) | NOT AVAILABLE on the current contract | The serve contract exposes no hidden states, and `/v1/embeddings` on a generate-only model refuses — the refusal is live-verified (FEATURE-MAP §2) and is the receipt. This route needs upstream tesserax changes outside our control. |

Two open points inside candidate A, stated at their grades:

- **Serve shape.** `--also <model and flags>` serves
  additional models from one process, routing by the body's
  `model` field — READ-IN-SOURCE only (FEATURE-MAP §5), and
  the map itself flags multi-model serving as breaking the
  panel's one-model conversation shape. The design's
  recommendation is a **second tesserax serve instance** with
  `--task embed` on its own port: process isolation, the chat
  shape untouched, the embedder independently restartable.
  The cost is a second process to supervise. This is a
  design recommendation, not a founder decision; it can be
  settled at build time.
- **Co-residency on the box: UNVERIFIED.** No weights size
  for embeddinggemma-2 appears in the record read for this
  note, and no device run has served it beside the chat
  model on the 8 GB card. The spike (§6) runs on this VM's
  class of hardware first for the retrieval numbers; the
  device co-residency check is a named step of any build,
  not an assumption of this design.

**The one decision owed: the embedding source for the
semantic lane — A (recommended), B, or defer the lane.**

## 5. Receipts and failure honesty

A semantic-lane answer carries its provenance or it does not
ship. The lane's result object adds:

- `embedder`: the full id (recipe@pin under candidate A).
  A ranking produced by embedder A is not comparable to one
  by embedder B; results from different embedders are never
  blended, averaged, or silently substituted.
- `bound`: the exact lane's selection that was ranked
  (surface/kind/thread/supersedes terms, and the set size) —
  the governed set, stated.
- `scores`: cosine values, labeled **reported by the lane**.
  A score is a statement about two texts under one embedder,
  not a fact about a record. Downstream surfaces (the
  conversation ask's context block above all) must not
  promote a score into a claim.

Failure honesty, following the layer's existing pattern
(BUILD.md §"Conversation integration": absence is always
stated in the `meta` event, never silent):

- Embedder down, refusing, or unconfigured ⇒ the semantic
  lane reports itself **unavailable, with the reason**, and
  the exact lane's answer stands in exact-lane order.
- The fallback is the keyword order wearing its own name.
  The semantic lane never silently degrades to keyword while
  wearing semantic's clothes: a result either carries a lane
  receipt (§5 above) or it is an exact-lane result, and the
  `context` meta the ask already emits says which.

## 6. The spike — specified, not run

The smallest exercise that grades this design. Dispatches
only on the founder's word, after the §4 decision.

- **Corpus:** the existing mem test fixtures
  (`tests/test_mem.py`) extended with a labeled paraphrase
  set: query/record pairs whose relevance shares **no token**
  — the keyword blind spot (§1) made measurable. Hand-labeled
  relevant sets per query; labels ship with the fixture.
- **Arms:** (1) keyword-only, as built today; (2)
  bounded-semantic: exact selection, then brute-force cosine
  re-rank inside the set; (3) unbounded brute-force semantic
  over the whole store, as the control that prices the bound.
  Plus a failure arm: embedder killed mid-run.
- **Scale points:** the fixture corpus as-is, and a synthetic
  5,000-record store generated from fixture templates, to
  feel the §3 threshold's edge (per-query wall time per arm).
- **Metrics:** recall@5 and recall@12 per arm (against the
  labels); wall time per query; **bytes stored per lane** —
  arm 2 must add zero canonical bytes (assert the mem.db
  schema is byte-identical before and after; no new column,
  no new table).
- **Pass criteria:** bounded-semantic beats keyword-only on
  the paraphrase subset by a margin stated before the run;
  bounded recall within a small stated epsilon of unbounded
  (the bound must not be what loses recall); the failure arm
  returns unavailable-with-reason plus the exact-lane answer;
  every arm-2 result carries a complete §5 receipt.
- **Not in the spike:** the graph index (below threshold by
  design), any panel surface, any change to mem.db. The spike
  is a harness beside the tests, graded like the Mycelial
  exercise: numbers MEASURED or the claim does not print.

## Close

- **What stays DESIGN:** the semantic lane itself, the
  derived graph index, the second-instance embed serve, and
  every recall number for this layer. Nothing in this note
  changes mem.db, the verbs, or the panel.
- **What is already true without it:** the exact lane, the
  provenance pull, and the append-only store are built
  (SOM-DOC-11009) and are not waiting on this design.
- **The one decision owed:** the embedding source (§4) —
  candidate A, the tesserax embeddings endpoint with the
  pinned embeddinggemma-2 recipe, is the recommended and
  only contract-verified route.
- **Next step:** the §6 spike, on the founder's word after
  the decision.
