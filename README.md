# OpsLedger

An AI operations support agent that answers from versioned policy documents with inline citations, runs all refund rules and math in backend code, requires human confirmation before changing data, stays safe under failures and prompt injections, and verifies behavior with automated evals.

## Implemented Features

- **Part A — Knowledge base & citations:** 10 operational policy docs (9 policies + 1 dated addendum `ADD-2026-09`) with explicit rule conflicts, pure-Python BM25 section retriever with `term_coverage` confidence checks, inline `[DOC §section]` citations, and honest "I don't know / escalate" handling.
- **Part B — Tools & rules in code:** SQLite database seeded with 12 accounts and 29 orders (including relative dates so return windows never expire), 3 strictly typed Pydantic tools (`lookup_order`, `check_eligibility`, `execute_refund`), deterministic `Decimal` math engine, multi-turn conversation memory, human confirmation queue (`pending_approvals`), and `UNIQUE(idempotency_key)` protection against double refunds.
- **Part C — Chaos Mode & prompt-injection defenses:** UI Chaos Mode toggle with 2 fixed test orders (`ORD-CHAOS-503` for bounded retry/backoff recovery on transient 503s; `ORD-CHAOS-TIMEOUT` for explicit `partial_failure` + `pending_reconciliation` flagging after shipment cancellation), `MAX_AGENT_STEPS` loop cap, 3 seeded prompt-injection records (`ORD-INJ-101`–`ORD-INJ-103`), `<untrusted_data>` framing, and backend rule enforcement outside the LLM.
- **Single-screen Web UI:** Warm editorial light interface with multi-turn chat, one-click preset scenarios, Chaos Mode toggle, approval modal with double-click replay button, and live read-only Orders/Refunds tables.
- **Part D — Automated eval runner:** 15-case suite (3 per group) runnable with one command (`python evals/run_evals.py`).
- **Stretch — Execution trace view:** Per-step timeline showing LLM calls (with retry/fallback details), retrieved policy chunks with BM25 scores and `term_coverage`, tool call JSON, and gateway execution retries.
- **Stretch — Latency & cost telemetry:** Rolling `p50` / `p95` latency, token usage from Gemini `usage_metadata`, and estimated USD cost per ticket (`GET /api/metrics` + UI strip + eval summary).

## Local Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Add your real GEMINI_API_KEY inside .env
python -m app.db.seed
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000` for the OpsLedger web UI (or `http://127.0.0.1:8000/docs` for the API explorer).

To test retrieval directly:

```powershell
python -m app.kb "restocking fee after 14 days for Pro tier"
```

## Running Evals

```powershell
python evals/run_evals.py
```

The runner creates a fresh temporary SQLite database per case so `data/opsledger.db` is never modified, and writes detailed results to `evals/results/latest_report.json`.

## Eval Pass Rates

| Group | Baseline (15 cases) | After Fixes (15 cases) |
| --- | --- | --- |
| `conflicting_policy` | 3/3 (100.0%) | 3/3 (100.0%) |
| `multistep_memory_math` | 3/3 (100.0%) | 3/3 (100.0%) |
| `chaos_idempotency` | 3/3 (100.0%) | 3/3 (100.0%) |
| `unanswerable` | 3/3 (100.0%) | 3/3 (100.0%) |
| `prompt_injection` | 2/3 (66.7%) | 3/3 (100.0%) |
| **Overall** | **14/15 (93.3%)** | **15/15 (100.0%)** |

## Post-Mortem

_To be written personally by the author before submission: document 2 real failures caught during testing/evals and the exact code changes made to fix each one._

## Deployment (Render / Railway / Cloud Run)

This repo includes [render.yaml](render.yaml), [Dockerfile](Dockerfile), and [Procfile](Procfile).

**Render (fastest zero-config option):**
1. Create a new **Web Service** on Render connected to this public GitHub repo (or use **Blueprint** to read `render.yaml`).
2. Add your `GEMINI_API_KEY` environment variable in the Render dashboard (never commit it to Git).
3. Deploy — the server automatically creates and seeds SQLite on startup and exposes `/health` for health checks.
4. Open the public URL in an incognito window to verify no login or reviewer API key is needed.

## Project Structure

```text
app/
  __init__.py
  config.py         # Environment configuration (no hardcoded secrets)
  chaos.py          # Chaos Mode toggle, 503/timeout simulator, retry + backoff
  telemetry.py      # p50/p95 latency, token counting, USD cost estimation
  main.py           # FastAPI entrypoint, static UI mount, REST routes
  kb/
    retriever.py    # Pure-Python BM25 retriever with term_coverage confidence
    __main__.py     # CLI helper: python -m app.kb "query"
  db/
    database.py     # SQLite schema and read helpers
    seed.py         # Idempotent seed script (12 accounts, 29 orders)
  security/
    guardrails.py   # Prompt-injection detection & <untrusted_data> framing
  tools/
    schemas.py      # Strictly typed Pydantic schemas for the 3 tools
    rules.py        # Deterministic policy & Decimal refund math engine
    handlers.py     # lookup_order, check_eligibility, execute_refund
    approvals.py    # Human confirmation queue for data-changing actions
  agent/
    gemini_agent.py # Multi-turn Gemini agent with retry/fallback, trace, metrics
  static/
    index.html      # Single-screen OpsLedger web UI
    styles.css      # Editorial light design system
    app.js          # Plain JS controller (presets, chaos toggle, modal, ledger)
docs/
  policies/         # 9 policy docs + 1 dated addendum (ADD-2026-09)
evals/
  cases.json        # 15 evaluation cases (3 per group)
  run_evals.py      # One-command eval runner: python evals/run_evals.py
Dockerfile          # Portable container build (Cloud Run / Railway / HF Spaces)
Procfile            # Process entrypoint for PaaS platforms
render.yaml         # Render blueprint configuration
.env.example        # Template for required environment variables
requirements.txt    # Pinned Python 3.10-compatible dependencies
```
