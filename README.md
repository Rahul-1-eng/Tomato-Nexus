# Tomato Nexus
**A resilient, cost-aware LLM gateway for 40 product teams.**

India AI Open · AI Engineer · Scale · Round 2

## Live development environment

**Public dashboard (Vercel):** https://tomato-nexus.vercel.app/  
**Direct gateway (Render):** https://tomato-nexus-gateway.onrender.com

The Render Free service and actual isolated Neon PostgreSQL admin queries returned HTTP 200 on December 22, 2026. Both real providers are configured and passed a bounded 10/10 live gateway smoke test on December 22. This is a development milestone, not the final competition submission; further scoring, security and readiness checks are planned.

Start with the no-key **Recruiter demo** at the top of the dashboard, which presents [sanitized recorded evidence](docs/public-demo-evidence.md) from real provider tests, synthetic refund/evaluation cases, and controlled local benchmarks. For a two-minute live routing and failover demo, see the [walkthrough](docs/WALKTHROUGH.md#two-minute-live-demo-team-key-only). A bounded evaluator team key is sufficient for the playground; no public admin credentials are included.

## Current status (engineering milestone)
This is a work-in-progress, not a completed submission or a claimed competition score. Local regression tests use controlled HTTP fixtures. The deployed service has separately passed real Gemini and Groq gateway checks. The load tests use synthetic providers and isolated ledgers; a deployed performance benchmark is not claimed.

- Chat completions API, streaming SSE, function tool declarations and team keys.
- Policy routing, request-scoped chaos simulation, retries, circuit breaker and fallback before streaming starts.
- Atomic per-team and global budget reservations, rate limiting and reconciliation.
- Indian phone, email, Aadhaar and PAN pattern redaction, Hindi/Devanagari digits, blocked topics, strict JSON validation plus one repair attempt.
- Conservative, opt-in-by-deterministic-temperature semantic cache; Gemini embedding adapter when configured.
- Nonblocking bounded trace queue and p50/p95/team spend aggregation.
- Separate synthetic refund reference agent using only gateway calls and server-side authorization/idempotency.
- Independent control plane with prompt versions, promotion, datasets and queued two-model/two-version evaluation.
- Functional static admin dashboard for gateway health, team creation, policy and budgets, streaming playground and trace metrics.

The memory adapter is for development only. Two internal team keys are independently scoped and the production gateway uses the isolated PostgreSQL adapter. The control registry migration also passed a temporary-branch synthetic version promotion test; the parent registry was clean after application. The separate Tomato Nexus database schema was applied after synthetic SQL reserve/settle tests on a temporary branch; that branch was removed. Live PostgreSQL connectivity was separately verified. The December 24 disposable PostgreSQL CI verified cross-instance concurrency, global limits, duplicate settlement and key rotation. A deployed multi-instance benchmark remains unverified.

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

For the controlled evaluation hook, set `ENABLE_EVAL_HOOKS=true`. Never enable it on an unconstrained billing account. The hook is off by default and bounded by global ceilings and public evaluator maxima of INR 1 nominal, 12,000 tokens and 10 RPM; larger allocations require authenticated administrator access.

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
| M1 gateway | Live normal completions, both providers and SSE verified; real mock-agent tool calls verified |
| M2 routing/fallback | Live forced Gemini-to-Groq fallback verified; retry/circuit fixtures pass |
| M3 budgets/limits | Live PostgreSQL admin reads, public team creation and zero-budget 429 verified; disposable PostgreSQL CI passed competing reservations across two pools, global caps, duplicate settlement and revocation; deployed concurrency benchmark pending |
| M4 semantic cache | Live identical and paraphrased deterministic prompts hit Gemini embedding-based cache; isolation and fallback-cache regression tests pass |
| M5 guardrails/schema repair | Live blocked topic 400; local PII, schema-repair and malformed input rejection tests pass; real Gemini strict-schema response verified; Groq strict-schema verification pending |
| M6 prompts/evals | Version promotion and four background evaluation combinations tested locally; Live version promotion persisted; 2 versions × 2 providers × 2 cases completed, improved prompt 2/2 on both |
| M7 tracing | Live PostgreSQL trace aggregation and zero dropped/persist-failed in sampled metrics; dashboard implemented |
| M8 refund agent | Live mock lookup, rejection without confirmation, confirmed synthetic refund and duplicate detection observed |
| G1 Admin UI | Public recorded-evidence walkthrough verified in browser; team creation/update and key rotation verified locally; live authenticated admin acceptance pending |
| G2 | Local controlled benchmark: 250/250 streams complete, p95 overhead 13.14 ms; three repeat fixture runs (22.42–46.06 ms p95); independent-process TCP loopback 150/150 streams with p95 completion overhead 561.31 ms (target not met); three disposable PostgreSQL CI runs completed all 450 measured streams (p95 completion overhead 322.89–512.04 ms) |
| G3 | Eight real direct-provider requests across four synthetic paired prompts (both models 4/4); production traffic mirroring is not claimed |
| Bonus | Hindi digit PII fixtures pass; protected read-only MCP analytics tested locally; deployed endpoint rejects unauthenticated calls; live authenticated verification pending; A/B pending |

See the [submission handoff](docs/SUBMISSION.md), [deployment instructions](docs/DEPLOYMENT.md), [walkthrough preparation](docs/WALKTHROUGH.md), [raw benchmark samples](docs/benchmark-local.json), [AI_USAGE.md](AI_USAGE.md) and [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md). Only verified results should be copied into a submission.


## Reproducible controlled load test

Run `python -m scripts.benchmark_streams`. The recorded result uses a simulated upstream, in-process HTTPX ASGI transport and the memory ledger; no live provider or deployed network traffic is claimed. The p95 is the nearest-rank percentile of completion time minus measured upstream elapsed time. This is not a network first-token measurement.

Run `python -m scripts.benchmark_network --output /tmp/nexus-network.json` for a separate, real loopback HTTP measurement: three independent processes, full-concurrency connection-pool warmup, direct measurement of the first and final SSE events, and usage/settlement verification. [Raw local measurements](docs/benchmark-network-local.json) show 150/150 measured streams and 50 warmups completed, 3,400 tokens settled, zero residual reservations and no trace delivery failure. At concurrency 50, p95 first-event overhead was 571.82 ms and completion overhead 561.31 ms (not below 50 ms). Three CI runs with disposable local PostgreSQL also completed every request and reconciled all tokens, with p95 completion overhead 404.29, 512.04 and 322.89 ms. See [Day 4 evidence and CI artifacts](docs/DAY4.md). The results measure the client-to-gateway-to-stub TCP path on one machine, not production internet/provider latency. Both methodologies and their limitations are intentionally reported.

### Shadow evaluation

Use a separate budget-limited team key: `SHADOW_TEAM_KEY=... python -m scripts.shadow_report --url https://YOUR-GATEWAY --primary gemini --shadow groq --run`. This sends eight synthetic requests, preserves the primary answer and reports separate exact-match results, provider attribution, latency, nominal cost and fallbacks without storing actual response content. Cache bypass and explicit provider attribution keep fallback results separate from direct-model scores. The [December 24 report](docs/shadow-report.json) records eight actual direct-provider responses; this is not production traffic mirroring.

## Deployment cost model

For observability and policy routing, the demonstration ledger uses nominal published paid-tier list prices, not invoices. A deliberately rounded reference conversion of ₹93 per USD is used (RBI reference rate ₹92.3659 on December 18, 2026). Gemini 3.5 Flash-Lite input/output: $0.30/$2.50 per million tokens; Gemini Embedding 2 text input: $0.20; Groq GPT-OSS 20B input/output: $0.17/$0.36. Actual free-tier billing may be zero; nominal consumption remains visible so cost-routing and budgets are meaningfully testable. Rates are configurable, and actual model availability and quotas require provider-account confirmation.

Sources: [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing), [Groq models/pricing](https://console.groq.com/docs/models), [RBI exchange-rate reference](https://rbi.org.in/).

### Live evidence (22 December)

- [10/10 live gateway smoke checks](docs/live-smoke.json)
- [Two prompts × two models × two cases](docs/live-prompt-eval.json)
- [Real semantic cache tests](docs/live-cache-smoke.json)
- [Synthetic refund agent traces](docs/live-refund-demo.json)

The nominal INR values are not actual invoices. Both provider outputs and agent state are for synthetic evaluation only. The simple two-case evaluation uses expected-substring scoring and is not a general accuracy benchmark.


### December 23 checkpoint

- Local regression suite: 20 passing tests, one skipped (isolated PostgreSQL integration branch required).
- Malformed roles, nested content, nonfinite numbers, excessive nesting and external schema references now fail before any upstream request. Schema validation also uses a registry that never retrieves external resources.
- Fallback-provider responses are not inserted into the primary provider's semantic cache; the recovery path is covered by a regression test.
- [Read-only MCP analytics](nexus/mcp_analytics.py) exposes three admin-authenticated tools at `/mcp/` over streamable HTTP; the SDK protocol handshake, list and tool invocation pass locally. Keys remain private.
- [Day 2 evidence and limitations](docs/DAY2.md).

For the live demo, allow up to a minute for an idle free Render instance to start. The dashboard and health endpoint do not require an admin key; use the bounded public evaluator hook for a temporary team API key. The protected admin panel requires the host operator's own admin credentials. No reusable secret is included in the repository.

### December 23 release evidence

The hardened gateway release is live on Render. The [bounded release check](docs/live-dec23.json) passed 9/9 checks, including actual Gemini JSON-schema output and Groq completion, both without fallback, malformed input rejection and MCP unauthenticated 401. The authenticated MCP tool invocation remains verified locally only.

[All three repeated load-test runs](docs/benchmark-dec23.json) completed 750/750 simulated requests at 50 concurrent streams, with p95 overhead 46.0643, 27.3759 and 22.42 ms respectively. These are controlled in-process fixture measurements, not real-provider or hosted traffic results. All three runs are included rather than selecting the fastest.

### December 24 checkpoint

- [Day 3 report](docs/DAY3.md): bounded paired comparison of four synthetic prompts on Gemini and Groq, no fallback or cache hit; each provider returned four exact normalized matches.
- New isolated PostgreSQL 16 service in GitHub CI applies both migrations and exercises concurrent two-instance reservations, global limits, duplicate settlement and key rotation. No production database secret is used.

### Evaluator-first dashboard and public key allocation policy

The public walkthrough separates recorded evidence from actual live responses. The request lifecycle diagram, eight-response paired model replay, existing safe refund replay and benchmark tables are accessible without a key. The live playground is separate from the collapsed, authenticated operator console.

Public evaluator key creation now validates nominal budget, token allowance and rate ceilings before creating a team. Default: INR 1, 10,000 tokens, 5 RPM; maximum: INR 1, 12,000 tokens, 10 RPM. These are accounting limits; provider billing settings are separate. Admin-scoped team creation supports larger controlled allocations, while all teams remain subject to the gateway-wide caps. The public endpoint is still unsuitable for unrestricted production onboarding; it is a bounded competition demo.

### December 25 verification

[Day 4 report](docs/DAY4.md) covers all four overnight TCP benchmark runs and a new concurrency sweep (258 measured streams, 1/10/25/50 concurrent). There is also explicit regression coverage for interrupted SSE: never replay after delivering output, preserve known usage or settle a conservative estimate, emit a sanitized partial trace, and release reserved budget exactly once. The network-path <50 ms requirement at 50 concurrency is not met. See [submission and walkthrough handoff](docs/SUBMISSION.md) for the precise scope of live vs local evidence and remaining eligibility check.

### Decoupled frontend hosting

The static dashboard is published from the repository root on Vercel Hobby using
`vercel.json`, independently of gateway availability. API routes still reach the
existing Render gateway, and recorded evidence remains usable if it is sleeping.
Read [deployment instructions](docs/DEPLOYMENT.md#independent-static-frontend-vercel).


### Optional prompt A/B and model attribution (review enhancement)

Authenticated control-plane endpoints under `/api/admin/prompts/{name}/experiment` configure/get a challenger split and `/experiment/stop` reverts it. The existing `/render` route accepts an optional opaque synthetic `subject`; otherwise behavior is unchanged. The operator-console preview can configure, preview or stop an experiment without a model request. Experiment configuration persists within migration 002's existing registry JSON; it does not record subject identifiers or live conversion data. Native PostgreSQL CI verifies persistence and restart behavior. Evaluation reports separate positively identified direct-provider scores from fallback, cached and error outcomes. This component is under review and does not represent production A/B traffic or new live provider evidence.
