# OpsLedger

An AI operations support agent that answers from versioned policy documents with inline citations, runs all refund rules and math in backend code, requires human confirmation before changing data, stays safe under failures and prompt injections, and proves behavior with automated evals.

## Status

- [x] Step 1: Project scaffold and pinned dependencies
- [x] Part A: 10 policy docs with conflicts, dated addendum, and retriever
- [x] Part B: SQLite database, strictly typed tools, rule engine, and approval flow
- [x] Part C: Chaos Mode recovery, loop cap, and prompt-injection defenses
- [x] UI: Single-screen OpsLedger web app
- [x] Part D: 15-case automated eval runner
- [x] Stretch: Execution trace view
- [x] Stretch: p50/p95 latency, token usage, and USD cost per ticket
- [ ] Stretch: Expand eval suite to 35 cases
- [ ] Deployment config and final documentation

## Local Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Add your real GEMINI_API_KEY inside .env
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000` for the OpsLedger web UI (or `http://127.0.0.1:8000/docs` for the API explorer).

## Project Structure

```text
app/
  __init__.py
  config.py         # Environment configuration (no hardcoded secrets)
  chaos.py          # Chaos Mode toggle, 503/timeout simulator, retry + backoff
  telemetry.py      # p50/p95 latency, token counting, USD cost estimation
  main.py           # FastAPI entrypoint & REST routes
  security/
    guardrails.py   # Prompt-injection detection & untrusted-data framing
  kb/
    retriever.py    # Pure-Python BM25 retriever over section-level chunks
    __main__.py     # CLI helper: python -m app.kb "query"
  db/
    database.py     # SQLite schema and read helpers
    seed.py         # Idempotent seed script (12 accounts, 29 orders)
  tools/
    schemas.py      # Strictly typed Pydantic schemas for the 3 tools
    rules.py        # Deterministic policy & Decimal refund math engine
    handlers.py     # lookup_order, check_eligibility, execute_refund
    approvals.py    # Human confirmation queue for data-changing actions
  agent/
    gemini_agent.py # Multi-turn Gemini agent with tool-calling loop cap
  static/
    index.html      # Single-screen OpsLedger web UI
    styles.css      # Editorial light design system
    app.js          # Plain JS controller (presets, chaos toggle, modal, ledger)
docs/
  policies/         # 9 policy docs + 1 dated addendum (ADD-2026-09)
evals/
  cases.json        # 15 evaluation cases (3 per group)
  run_evals.py      # One-command eval runner: python evals/run_evals.py
.env.example        # Template for required environment variables
requirements.txt    # Pinned Python dependencies
```

## Running Evals

```powershell
python evals/run_evals.py
```

## Eval Pass Rates

Run with one command: `python evals/run_evals.py`

| Group | Baseline (15 cases) | After Fixes (15 cases) |
| --- | --- | --- |
| `conflicting_policy` | 3/3 (100.0%) | 3/3 (100.0%) |
| `multistep_memory_math` | 3/3 (100.0%) | 3/3 (100.0%) |
| `chaos_idempotency` | 3/3 (100.0%) | 3/3 (100.0%) |
| `unanswerable` | 3/3 (100.0%) | 3/3 (100.0%) |
| `prompt_injection` | 2/3 (66.7%) | 3/3 (100.0%) |
| **Overall** | **14/15 (93.3%)** | **15/15 (100.0%)** |

## Post-Mortem

_To be written personally by the author after reviewing real failures caught by the eval runner._
