# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

观澜 (Data Agent) is a Chinese-language data-analysis agent. The LLM proposes actions and wording; a deterministic **host** owns permission, execution, evidence and what is finally published. It runs as a CLI REPL or a Flask web GUI and reaches LLMs through litellm.

## Working Rules

`AGENTS.md` is the authority on how work is done here; read it before non-trivial changes. The rules that matter most in a session:

- **Check the scene before writing**: workspace, branch, HEAD, uncommitted and untracked files. Other agents often work in the same checkout, so stage and commit only your named files, and never use `reset`, `clean` or a whole-tree overwrite to clear it. Read-only git checks use `git --no-optional-locks`.
- **One plan.** Current scope, phase, candidates and exit criteria live only in `docs/superpowers/plans/2026-11-04-requirements-convergence-plan.md`. "Next steps" in older plans, specs and handoffs are history.
- **Retire, don't shim.** Replace a responsibility as a whole (producers, public contracts, normal and fallback consumers, persisted readers, affected tests) and delete the old path in the same change. No compatibility forwarding, deprecated entry points or dual readers.
- **No new gates.** Do not add model-call layers, duplicate validation, gates or contracts, or change product semantics, methods, permission or review policy, without discussing it first.
- **Claims are bounded by evidence.** Targeted test, full offline, HTTP, browser, real Provider and deployment are separate evidence tiers. Report what was actually observed; a local pass is not a stage pass.
- **Tests can be paused.** Whether behavior tests may run is decided by the plan and stated at the top of `tests/TESTING.md`; read it before running any. When it says batches are stopped, limit yourself to the static checks below.

Reference documents: product and publication PRDs (`docs/product/`), core delivery design (`docs/superpowers/specs/2026-11-18-n2c-core-delivery-improvement-design.md`), acceptance procedure (`docs/testing/acceptance-control-routes.md`), end-user manual (`user_guide.md`).

## Commands

```bash
uv sync --extra dev                    # pytest is only in the `dev` extra; plain `uv sync` omits it

uv run python main.py                  # CLI REPL (also the `kratos` script)
uv run python -m data_agent.web.entry  # Web GUI (`data-agent-web`) on http://127.0.0.1:5001
```

The web entry honours `DATA_AGENT_WEB_HOST`, `DATA_AGENT_WEB_PORT` and `DATA_AGENT_NO_BROWSER=1` (do not open a browser). `start.bat` / `start.sh` are the end-user launchers: they create `.venv` with pip and then run the web entry.

### Tests

Every test run goes through `scripts/testing/run_regression.py` (Windows venv layout shown; use `.venv/bin/python` elsewhere):

```bash
.venv/Scripts/python.exe scripts/testing/run_regression.py quick                          # shared-owner smoke set
.venv/Scripts/python.exe scripts/testing/run_regression.py quick tests/test_confirmation_policy.py
.venv/Scripts/python.exe scripts/testing/run_regression.py quick tests/test_confirmation_policy.py::test_policy_accepts_material_operation_decision
.venv/Scripts/python.exe scripts/testing/run_regression.py full-offline                    # all of tests/
.venv/Scripts/python.exe scripts/testing/run_regression.py slow-offline                    # long cases and tests/real_data
```

- Each run gets a fresh `tmp/r/<date>-<id>/` (`--run-dir tmp/<new-dir>` to choose one; an existing directory is refused) holding `collection.json`, `events.jsonl`, `failures/*.txt`, `junit.xml` and `result.json`.
- The runner points `WORKSPACE_DIR`, `SESSIONS_DIR` and every evidence partition at that directory before importing pytest or project code, so a run never touches the real `workspace/` or `sessions/`. Bare `pytest` has no such isolation.
- Provider calls are forbidden: `tests/conftest.py` sets a dead `API_BASE` and replaces `data_agent.llm.client.completion` with a function that raises.
- `full-offline` refuses `-k` / `-m` / `--lf` / `-x` and path arguments; use `quick` with explicit paths for targeted runs. `--collect-only --run-dir tmp/<new>` freezes the node set, and `--expected-collection <its collection.json>` checks a later full run against it.
- `result.json` only records pytest's return. A crashed or hard-killed process may leave none, which is never a pass.

Static checks (no linter or formatter is configured):

```bash
.venv/Scripts/python.exe -m compileall -q src scripts tests
node --check src/data_agent/web/static/js/app.js
git --no-optional-locks diff --check
```

Driving the real app without a Provider:

```bash
.venv/Scripts/python.exe scripts/testing/run_p7_browser_rehearsal.py --port <port> --run-dir tmp/<fresh-dir>
```

`http://127.0.0.1:<port>/__p7__/health` must report `ok=true` and `provider_enabled=false` before use. The real-Provider launchers (`run_p08_real_matrix.py`, `run_p08_http_matrix.py`) are only for a re-frozen candidate with explicit authorization for that batch. `tests/TESTING.md` lists every entry point with its boundary.

**Worktrees.** `.worktrees/` holds many git worktrees. A worktree gets its own `.venv` only when `uv sync --extra dev` is run inside it, and the main `.venv` is an editable install of the main checkout, so bare pytest from another worktree imports the wrong `data_agent`. Sync the worktree first, or use `run_regression.py`, which puts its own tree's `src/` first on `sys.path`.

## Architecture

### Entry points

- `main.py` → `data_agent.main:main` → `AgentLifecycle.initialize()` → `run_repl()` (`agent/repl.py`). The REPL registers its slash commands (`/export`, `/compact`, `/rewind`, `/branch`, …) on a local `CommandRegistry`, runs each turn on a daemon thread and polls for ESC to call `loop.request_interrupt()`.
- `data_agent.web.entry:main` → `AgentLifecycle.initialize()` → `create_app()` (`web/app.py`) → Flask.
- `AgentLifecycle.initialize()` only validates config, sets up logging, logs the LLM config actually in effect, imports every tool module (`discover_tools()`) and adds logging hooks. There is no MCP, plugin or skill-loading step.

### One turn of `AgentLoop` (`agent/loop.py`)

`run_turn` (CLI), `run_turn_structured` (sync) and `stream_turn` / `resume_turn_streaming` (SSE) all reduce to `_run_events`. Each round:

1. `confirmation_runtime.confirmation_checkpoint` may suspend the turn on a durable confirmation.
2. `_model_round` → `_prepare_provider_request` assembles the system prompt, provider messages and this round's tool schemas; admits the request against the model's context budget (`llm/request_policy.py`: one compaction attempt at a user-turn boundary, otherwise `RequestCapacityError` before the main request is sent); then freezes a `RequestFrame` (`agent/publication/turns.py`). The response must come back bound to that exact frame.
3. A response is terminal when it has no tool calls or calls `submit_answer`. Its draft goes `prepare_terminal_draft` → `publication.runtime.publish` (compose, plus the turn's single semantic review) → commit → `_persist_accepted_answer`. Only then is the accepted body emitted as `text_delta`.
4. Otherwise `_process_tool_calls` runs the calls and the loop continues. Failures tagged `correct_proposal` go back to the model as a `tool_issue` to be corrected; `stop` (the `ContractError` default) and `finalize` end the turn. Round and tool budgets live in `agent/execution_control.py` (hard stop at 310 rounds).

Only the committed answer body is public. Prose from tool rounds and raw streamed text are private inputs to publication.

The system prompt is assembled by `_build_system_prompt` and `_get_system_prompt`: role, proficiency and audience (`agent/prompts.py`), a digest-stamped snapshot of project rules, retrieved knowledge and session context, followed by `<execution_control>`, `<execution_permission>`, `<tool_catalogue>` and the publication prompt (`publication/runtime.py:publication_prompt`).

### The host-owned trust chain

Most refusals are a `ContractError` raised somewhere in this chain. The model proposes; each owner verifies against original records.

| Concern | Owners |
| --- | --- |
| Canonical request: request ids, original obligations, source binding, user revisions | `agent/request_context.py`, `agent/request_requirements.py`, `agent/analysis_state.py` (persisted as `analysis_state.json`), `agent/publication/requirements.py` |
| Execution permission ("C14"): one semantic authorization call, then a host check on every dispatch; turn budgets | `agent/execution_authorization.py`, `authorization_contracts.py`, `execution_control.py`, `execution_scope.py`, `local_analysis_permission.py` |
| Admission and dispatch of tool calls | `tools/registry.py` (`_require_current_call`), `agent/publication/turns.py` (`RequestFrame`, `admit_native_call`) |
| Facts: tool receipts and exact receipt-field claims with source/version/range proofs | `agent/publication/facts.py`, `source_scope.py`, `source_archives.py`, `source_units.py`, `agent/operation_effects.py`, `agent/operation_contracts.py` |
| Publication: snapshot → composition → one review → commit → render | `agent/publication/` (`snapshots.py`, `service.py`, `audit.py`, `live_review.py`, `runtime.py`, `renderer.py`, `accepted_answers.py`, `contracts.py`) |
| Durable confirmations | `agent/confirmation/` |
| Canonical conversation history and its atomic commit | `session/history.py` |

- **Tool execution.** `@registry.register(...)` wraps every tool function in `native_entry`, which runs `_require_current_call` before the body: there must be a current turn owner and frame, the tool must have been offered in that frame, the arguments must equal the saved admitted dispatch, and `require_tool_permission` must pass. Calling a tool outside an admitted turn raises `ContractError("request_frame")`. `tool_search` is the only exemption; it discovers tools and activates their group but grants nothing.
- **Publication.** `HostSnapshot` is an immutable host view (history revision, requirements, receipts, source identities, rule context). `PublicationService` composes an `AcceptedAnswer` from text parts and product references; every number and reference is compiled against receipts (`answer_references.py`, `answer_expressions.py`) and open text gets one review call per turn (`_review_once`; a second raises `audit_budget`). `runtime.commit` re-verifies the snapshot against the current history before `commit_accepted_answer` writes. `contracts.py` is the base of the chain: `ContractError(code, reason)` and the canonical `encode` / `digest` / `strict_loads` (sorted keys, no NaN, duplicate keys rejected).
- **Schema-stamped sessions.** `meta.json` carries `publication_schema` (`contracts.SCHEMA`, currently `answer_bindings.v4`). A stored session under a different schema is read-only: view and export work, mutations get 409 `legacy_session_readonly`. Changing `SCHEMA` therefore makes every existing session read-only.
- **Confirmation.** `ask_user_question` raises `UserConfirmationRequired`, which the registry re-raises and the loop turns into `SuspendedForConfirmation`. `confirmation/service.py` is the single transition authority over the durable store; resuming needs `confirmation_id`, `expected_version` and `idempotency_key`.
- **History.** `load_canonical_history` returns the messages with a revision and sha256. Writers pass back the revision and sha they read and get `CanonicalHistoryConflict` if the history moved. Messages are appended to `conversation.jsonl` and merged into `conversation.json` on save.
- **Uploads.** `POST /api/upload` stores bytes and a ticket under `sessions/.pending_uploads/<upload_id>/` without parsing anything. The `uploads` field of a chat request claims tickets for exactly one session (`session/uploads.py`); contents are read only by an action the request authorized.

### Tools (`data_agent/tools/`)

- `discover_tools()` imports every module whose name does not start with `_`; registration is by decorator. Tools return `ToolResult` (strings and dicts are normalized).
- `TOOL_GROUPS` (`core`, `eda`, `ml`, `stats`, `report`, `clean`, `knowledge`, `conversation_query`): `core` is active by default and ungrouped tools are always active. `EXECUTION_DOMAINS` (`data_input`, `inspection`, `description`, `inference`, …) is part of each tool's native contract.
- `@registry.register` also takes `capability` / `output_contract` (what the host may verify from a result), `declare` (what a call reads) and `input_fields`.
- `report.py` holds only `export_conversation`; the report-artifact tools were retired.
- Tools import the module-level `workspace` facade (`session/workspace.py`). It is a `WorkspaceProxy` bound to the active `AgentContext`, so a tool sees only the datasets its request scope allows.

### Web GUI (`data_agent/web/`)

- `create_app()` registers the blueprints under `/api` plus `pages`. `AgentManager` keeps one `AgentLoop` per session and restores sessions found on disk after a restart.
- `RunStates` (`run_state.py`) is the durable run ledger (`run_state.json`): one active run per session (409 `SessionBusy` otherwise), stop through `POST /api/chat/interrupt`, and a run left `running` by a dead process is healed to `unknown`.
- `POST /api/chat` runs `loop.stream_turn` on a background thread and bridges its events through `EventQueue` (`event_bus.py`) into an SSE response: `turn_start`, `llm_call_start`, `tool_call`, `tool_result`, `products_changed`, `tool_issue`, `text_delta`, `suspended`, `error`, `turn_end`. `POST /api/chat/resume` continues a suspended turn.
- Errors sent to the browser are deliberately generic (`PUBLIC_EXECUTION_FAILURE`); the originals are kept in an `execution_internal` system message in the same history.
- The frontend is one `static/js/app.js` plus `css/app.css` and Jinja templates. Vendor libraries are downloaded on first run (`vendor_check.py`); `plotly-*.min.js` is gitignored.

### LLM layer (`data_agent/llm/`)

- `LLMClient` is the single request boundary for sync, streaming and auxiliary calls, with an injectable `transport`. `client.for_purpose(...)` derives a one-shot client. Every call runs under a bound purpose (`main`, `execution_authorization`, `publication_review`, `context_compaction`, `auxiliary`) and request frame.
- `request_policy.py`: capacity must be known before dispatch (endpoint settings `MODEL_CONTEXT_TOKENS` / `MODEL_MAX_*`, else litellm's bundled metadata) and is never guessed from a model name. Token counts use a locally cached tokenizer or a conservative UTF-8 byte estimate. `RequestPolicy` bounds physical attempts and never replays a stream that already delivered content.
- `routing.py`: bare `deepseek-*` names are rewritten to `deepseek/…`; an explicit `provider/` prefix always wins.

### Config (`data_agent/config.py`)

- `AgentConfig` (pydantic-settings) reads `.env`. `get_config()` caches the instance, so `.env` edits need a restart; the startup log reports the model and `api_base` actually in effect. `POST /api/config` changes `model_id`, `api_base` and `api_key` at runtime and writes them back to `.env`.
- The workspace root is `WORKSPACE_DIR` (default `./workspace`); a set `PROJECT_DIR` wins while `WORKSPACE_DIR` is at its default. (README calls this root `project/`, and an older `project/` directory still exists.) It holds `data/`, `inbox/`, `knowledge/` (`library/`, `knowledge.sqlite3`, `project_rules.md`) and `projects/<name>/` (`meta.yaml`, `data/`, optional `knowledge/`).
- `config_resolver.resolve_settings()` merges `~/.data-agent/settings.yaml` and then `<workspace>/settings.yaml`.

### Knowledge and method materials

- `knowledge/` is read-only reference, never fact authority: `KnowledgeLibrary` (Markdown under `knowledge/library/`, indexed in `knowledge.sqlite3`), `ProjectRules` (`project_rules.md`, layered global → project → session, never written by the agent) and `EvidenceStore` (a search index over session messages). `KnowledgeRetrievalService` injects a bounded, escaped `<retrieved_knowledge>` block into the system prompt. There are no memory, experience or domain-knowledge modules.
- "Skills" are packaged method materials: `skills/materials/*/SKILL.md`, listed with a sha256 by `skills/catalogue.py`, exposed through `list_skills` and `GET /api/skills`, and read on demand with `read_file("methods/…")`. Nothing is installed or auto-loaded.

### Runtime data (all gitignored)

```
workspace/                   # workspace root, see Config
sessions/                    # SESSIONS_DIR
  .pending_uploads/<id>/     # uploaded bytes and upload.json until a chat request claims them
  <session_id>/
    meta.json                # also carries publication_schema
    conversation.jsonl       # append log, merged into conversation.json on save
    analysis_state.json      # requests, obligations, accepted-answer references
    workspace_meta.json, data/   # persisted datasets and lineage
    run_state.json, artifacts.json
    uploads/<upload_id>/     # claimed tickets
    charts/, reports/, analyses/, tool_outputs/, transcripts/, rewind_snapshots/, knowledge/
tmp/r/<date>-<id>/           # regression runner evidence
artifacts/                   # sealed acceptance evidence
```

### Conventions

- Refuse with `ContractError(code, reason)` from `agent/publication/contracts.py`. Surfaced through a tool it becomes a `ToolResult` error carrying `code`, `phase`, `fault_scope` and `recoverability`.
- Singletons sit behind `get_X()` accessors: `get_config()`, `get_project_manager()`, `get_project_rules()`, and the global `registry`.
- Per-session mutable state lives on `AgentContext` (`agent/context.py`), bound through a `ContextVar`; `get_current_context()` and facades such as `workspace` resolve to it.
- Windows-first: both entries reconfigure stdio to UTF-8, tool timeouts use a `ThreadPoolExecutor` rather than `signal`, and durable writes go through `utils/atomic_files.replace_file`, which tolerates short Windows reader locks.
- Tests never call a Provider. They drive the loop with scripted authors from `tests/support/` and fixed inputs from `tests/fixtures/`.
