# Tomato Nexus
**A resilient, cost-aware LLM gateway for 40 product teams.**

India AI Open · AI Engineer · Scale · Round 2

## Current status (initial engineering milestone)
This is a work-in-progress, not a completed submission or a claimed competition score. Local tests use controlled HTTP fixtures, not real paid providers. The production provider keys, public deployment, live evaluation and performance load test still need verification.

- Chat completions API, streaming SSE, function tool declarations and team keys.
- Policy routing, request-scoped chaos simulation, retries, circuit breaker and fallback before streaming starts.
- Atomic per-team and global budget reservations, rate limiting and reconciliation.
- Indian phone, email, Aadhaar and PAN pattern redaction, Hindi/Devanagari digits, blocked topics, strict JSON validation plus one repair attempt.
- Conservative, opt-in-by-deterministic-temperature semantic cache; Gemini embedding adapter when configured.
- Nonblocking bounded trace queue and p50/p95/team spend aggregation.
- Separate synthetic refund reference agent using only gateway calls and server-side authorization/idempotency.
- Independent control plane with prompt versions, promotion, datasets and queued two-model/two-version evaluation.
- Functional static admin dashboard for gateway health, team creation, policy and budgets, streaming playground and trace metrics.

The memory adapter is for development only. The separate Tomato Nexus database schema was applied after synthetic SQL reserve/settle tests on a temporary branch; that branch was removed. The cloud container could not resolve the test endpoint for the Python integration test; live database connectivity and concurrent cross-instance testing remain unverified.

## Local setup

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -v
```

Copy `.env.example` to `.env`, configure your own provider accounts and source the environment (do not commit credentials). Configure provider model IDs, prices and account-level spend limits from official docs. Run the gateway:

```sh
uvicorn nexus.gateway:app --host 127.0.0.1 --port 8000
# Open http://127.0.0.1:8000/ for the dashboard.
```

For the controlled evaluation hook, set `ENABLE_EVAL_HOOKS=true`. Never enable it on an unconstrained billing account. The hook is off by default and bounded by global and per-team ceilings.

```sh
curl -X POST http://localhost:8000/api/eval/team -H 'Content-Type: application/json' -d '{}'
curl http://localhost:8000/api/eval/providers
curl -N http://localhost:8000/v1/chat/completions \
  -H 'Authorization: Bearer YOUR_TEAM_KEY' -H 'Content-Type: application/json' \
  -d '{"model":"auto","stream":true,"messages":[{"role":"user","content":"Explain binary search"}]}'
```

Do not place API keys in the README, frontend or Git history. For PostgreSQL, run the versioned migration on the isolated branch using a direct connection; then configure a pooled URL as `DATABASE_URL`. Read [ARCHITECTURE.md](ARCHITECTURE.md) for boundaries and trade-offs.

The synthetic agent runs independently:
```sh
uvicorn nexus.agent:app --host 127.0.0.1 --port 8002
# In another terminal, configure EVAL_TEAM_KEY and NEXUS_ADMIN_KEY for control:
uvicorn nexus.control:app --host 127.0.0.1 --port 8001
```

## Requirement tracker

| Requirement | Status |
| --- | --- |
| M1 gateway | Implemented locally with controlled provider fixtures; real providers pending |
| M2 routing/fallback | Implemented locally; live chaos verification pending |
| M3 budgets/limits | Memory concurrency and isolated SQL settlement verified; direct deployed integration pending |
| M4 semantic cache | Integrated cache and fixture vector tests pass; live embedding/accounting pending |
| M5 guardrails/schema repair | Local tests pass; live provider compatibility pending |
| M6 prompts/evals | Version promotion and four background evaluation combinations tested locally; PostgreSQL registry adapter added; migration 002 and live evaluation pending |
| M7 tracing | Async memory pipeline tested; PostgreSQL worker and functional admin dashboard implemented, live persistence pending |
| M8 refund agent | Local gateway-only mock-order tests pass; deployment pending |
| G1 Admin UI | Implemented locally; browser and live deployment verification pending |
| G2 | Local controlled benchmark: 250/250 streams complete, p95 overhead 13.14 ms; real host and PostgreSQL benchmark pending |
| G3 | Bounded synthetic shadow replay script added; no live comparison report yet |
| Bonus | Hindi digit PII fixtures pass; MCP analytics and A/B pending |

See [deployment instructions](docs/DEPLOYMENT.md), [walkthrough preparation](docs/WALKTHROUGH.md), [raw benchmark samples](docs/benchmark-local.json), [AI_USAGE.md](AI_USAGE.md) and [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md). Only verified results should be copied into a submission.


## Reproducible controlled load test

Run `python -m scripts.benchmark_streams`. The recorded result uses a simulated upstream, in-process HTTPX ASGI transport and the memory ledger; no live provider or deployed network traffic is claimed. The p95 is the nearest-rank percentile of completion time minus measured upstream elapsed time. This is not a network first-token measurement.

### Shadow evaluation

Use a separate budget-limited team key: `SHADOW_TEAM_KEY=... python -m scripts.shadow_report --url https://YOUR-GATEWAY --primary gemini --shadow groq --run`. This sends eight synthetic requests, preserves the primary answer and reports separate quality/latency/cost/fallbacks without storing actual response content. It does not mirror production traffic and has not been run against real providers.
