# 20-minute technical walkthrough preparation

The participant should be able to trace every important operation; this is preparation, not a script for an automated interview.

| Time | Demonstrate | Explain |
|---|---|---|
| 0–2 min | Gateway, two providers, admin page | Why route through one API for 40 teams? |
| 2–5 min | SSE and tool call, failed primary then fallback | Retry only before output; circuit breaker transitions |
| 5–8 min | Create team, set zero budget and low RPM, rotate key | Atomic reserve → provider usage → settle; global and team limits |
| 8–11 min | Paired cache prompts, redact Indian PII, block a topic | Tenant namespace, conservative cache gates, no raw prompt traces |
| 11–14 min | Two templates, two models, test dataset, promote | Scoring method, model routing, missing usage and fallback |
| 14–17 min | Open trace explorer, synthetic refund tool | Server-side authorization and idempotence |
| 17–20 min | 50-stream benchmark report and architecture | Explain measured versus unverified claims, failure and scaling limits |

Practice explaining: fixed-window rate limiting; deadlock prevention; duplicate settlement; what happens when an SSE stream breaks; why cache similarity is not proof of correctness; what happens if the database is unavailable; how to limit costs and evaluate models fairly. If a production feature has not passed real-provider testing, say so. In particular, distinguish the in-process ASGI completion overhead (<50 ms in three repeated fixture runs) from the three-process real loopback HTTP SSE test (561.31 ms p95 completion overhead at 50 concurrency in the recorded local run). The latter misses the target, which motivates profiling connection scheduling and database contention; neither measures a hosted production SLA.

## Public recruiter demo (no key)

Open the deployed dashboard and choose **Recruiter demo · no key required** at the top. Four scenarios present sanitized recorded evidence: normal and request-scoped failover; actual 2×2 evaluation cases; four mock refund states; three repeated controlled-local benchmarks. Use the scenario buttons and refund replay controls to navigate the static evidence. No provider requests, keys, team creation or real refunds occur. The existing health check is separate. The page links the [public evidence summary](public-demo-evidence.md), which identifies original sources and limitations. The small prompt dataset and local synthetic benchmark do not establish production accuracy or hosted latency.

## Two-minute live demo (team key only)

The dashboard opens with a public read-only guide. The project owner can privately issue an evaluator key if `ENABLE_EVAL_HOOKS=true` on the deployment. Start with a one-time team allowance of ₹1 nominal cost, 10,000 tokens, and 5 requests/minute. In PowerShell:

```powershell
$demo = Invoke-RestMethod -Method Post -Uri "https://tomato-nexus-gateway.onrender.com/api/eval/team" -ContentType "application/json" -Body '{"budget_inr":1,"rpm":5,"token_budget":10000}'
$demo.api_key
```

1. Paste the issued team key into Gateway playground only. Never paste the owner’s admin or provider keys. Select **Load normal sample**, then **Send request**. Expected route: Gemini, fallback false, if it is available.
2. Select **Load failover sample**, then **Send request**. With evaluation hooks enabled and Groq available, expect Groq, fallback true. The failure injection applies only to that request, not the deployment. Samples merely fill fields and preserve the provided team key, never mint teams or send requests.
3. If the request is rejected with 429, the dashboard maps the gateway error code to team rate, tokens, cost, or shared limits. Rate limits may resolve next minute. The gateway reserves worst-case retries/tool budgets before dispatch. For a team token/cost limit, select a shorter prompt or a smaller output cap, or ask the owner to inspect remaining allowance. A global limit is not solved by another team. No new automatic issuance endpoint or unrestricted public key is included; team slots and global credits are finite. All quoted cost ceilings are nominal accounting, not invoices. Live free-tier hosting may sleep, and configured providers may throttle or become unavailable. Historical results are linked, not fabricated as live output.
4. Use the collapsed **Operator console** for private administration. Admin-only access remains necessary for team management, traces, prompt registry/evaluation, and the synthetic refund agent. No admin key is needed for the playground.

Frontend fixture tests (including local evidence navigation and no outbound model requests): run `node --test tests/test_demo_ui.cjs`. They exercise the browser submit handler with mocked responses; they do not claim a new live-provider or browser deployment test.
