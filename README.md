# Imbuuid-Mem — an Omarchy plugin

The memory layer for the SoMaCoSF Omarchy plugin stack: one append-only, IMBUUID-keyed store where panels and services write memory and read it back.

## Install

```bash
omarchy plugin add https://github.com/SoMaCoSF/omarchy-imbuuid-mem --enable
```

- **Plugin:** `somacomarchy.imbuuid-mem`
- **Version:** 0.1.0
- **Status:** built

QML rendering is unverified until a device install; the store, search, and context logic are covered by the test suite in `tests/`, run green from this repo.

---

<!-- SOM-DOC-11009-v1.0.0 -->
<!-- Ghost Catalog: SOM-DOC-11009 | imbuuid-mem plugin somacomarchy.imbuuid-mem | SoMaCoSF -->

# Memory — somacomarchy.imbuuid-mem

The memory layer for the Omarchy surface stack (founder
directive, 2026-12-02). The stack has an installer/control panel
(somacomarchy.tessera), a model serving on loopback, and a
conversation panel — this plugin is the connective piece between
them: one typed place where every stack element (panels, the
spawn bridge, traces, RYD, the theme) writes memory and reads it
back, keyed on the IMBUUID substrate.

## The store

- **SQLite, created by the plugin on first run** at
  `~/.local/state/omarchy/imbuuid-mem/mem.db` (estate DB posture:
  plaintext SQLite default, UUIDs are keys). No hand setup.
- **Append-only.** Records are never updated and never deleted —
  the API has no such verbs. A correction is a new record whose
  `supersedes` names the record it replaces; the old record
  stays, marked superseded, and search/context skip it by
  default.
- **PROVISIONAL IMBUUIDs.** Record ids are UUID-shaped (version
  nibble 8) minted locally, exactly the conversation log's
  discipline: they key this local store only, claim no registry
  authority, and minting stays gated.
- **Record shape:** `{id, idStatus, kind, ts, source, summary,
  body, supersedes}` — `source` names the element that wrote it.

## The kind registry

Kinds are data, not schema. Seeded: `conversation`, `spawn`,
`trace`, `panel`, `note`. A new stack element registers its kind
(from this panel, or `mem-kind add`) and can write immediately —
no migration. `mem-add` refuses an unregistered kind and names
the route, so the registry stays typed.

## The API (bin/, JSON in/out)

| Verb | What it does |
| --- | --- |
| `mem-add --kind K --source S --summary "..." [--body '{...}'] [--supersedes ID]` | append one record; prints it |
| `mem-tail [n] [--kind K]` | most recent records, superseded marked |
| `mem-search <words> [--limit n] [--include-superseded]` | deterministic keyword retrieval |
| `mem-context <words> [--budget chars] [--top-k n] [--plain]` | bounded context block for prompt injection |
| `mem-stats` | totals + registry with counts |
| `mem-kind list \| add <name> [description]` | the registry |
| `mem-import [path]` | ingest the shared mem.jsonl, idempotent by id |
| `mem-export [path]` | JSONL dump of every record |
| `mem-probe` | one JSON status object for the panel |
| `mem-state get \| set` | this panel's settings store |

Retrieval is deterministic: BM25-style keyword scoring over
summary+body plus a small recency term. **No model calls**
anywhere in retrieval (v1).

## Conversation integration

When this plugin is present, `somacomarchy.conversation`'s ask
runs `mem-context` with each prompt and prepends the block as a
system message, so the model answers with the stack's memory in
view. The context budget and depth are **this** panel's settings
(mem-context applies its own defaults; the ask owns no context
settings and there is no cross-plugin settings file). When this
plugin is absent, asks proceed without context — and either way
the ask's meta event states whether context was injected, how
many records it held, or why not. Nothing fails silently and
nothing hard-depends.

Discovery of the `mem-context` executable, in order:
`$IMBUUID_MEM_CONTEXT`, the sibling plugin dir
(`../somacomarchy.imbuuid-mem/bin/mem-context`), PATH.

## Import

`mem-import` ingests the shared `mem.jsonl` (the Tessera /
conversation harness log) so the conversation's past is not
orphaned: records keep their ids, dedupe is by id (re-running
imports nothing twice), kind `ask` becomes `conversation`, and
unknown kinds are registered on import — the one auto-register
path; live writes go through the registry.

## Settings (panel controls only)

| Setting | Control | Default | Range |
| --- | --- | --- | --- |
| Context budget | spin box | 4000 chars | 200–40000 |
| Context records | spin box | 5 | 1–20 |
| Expanded | header button | off | the window's big shape |

Persisted at `~/.local/state/omarchy/imbuuid-mem/ui-state.json`
by `bin/mem-state`; a state file that does not parse is
preserved aside (`.corrupt-<ts>`), never silently wiped.

## Tests

VM-side logic tests: `python3 -m unittest discover -s tests -v`
— 29 tests (store, append-only enforcement, supersede chains,
registry, search ranking, context bounding, import/export, the
scripts as subprocesses). The conversation integration is
covered in the conversation panel's suite (25 tests). QML
device rendering is UNVERIFIED (no QML runtime on the build VM);
see BUILD.md.
