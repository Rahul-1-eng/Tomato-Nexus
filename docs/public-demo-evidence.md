# Public recruiter demo evidence (read-only)

The page presents **recorded evidence**, not a new live test. There are no raw trace identifiers, team or credential values, private prompts, or real payment records here. The walkthrough triggers no model or mutation requests; the dashboard retains its separate public health check and protected administrator / evaluator playground.

## Routing and resilience — recorded live gateway

- 22 December 2026, 07:13 UTC: 10/10 recorded live smoke checks passed. Gemini direct completion: HTTP 200, fallback false. Request-scoped simulation of Gemini failure: HTTP 200, result provider Groq, fallback true. Groq streaming also returned HTTP 200. Authentication, blocked topic, and zero-budget enforcement returned expected 401, 400, and 429.
- 23 December 2026, 02:51 UTC: 9/9 recorded live gateway release checks passed; configured providers 2, storage PostgreSQL. Direct Gemini and Groq completion checks returned HTTP 200.
- Sources: [live-smoke.json](live-smoke.json), [live-dec23.json](live-dec23.json), [request-scoped smoke implementation](../scripts/live_smoke.py). The failure injection was scoped to one request, not the provider service.

## Prompt comparison — recorded live evaluation on synthetic test cases

| Model | Prompt version | Correct cases | Accuracy | Mean latency (ms) | Nominal cost (INR) |
|---|---:|---:|---:|---:|---:|
| gemini | 1 | 2/2 | 100% | 13084.44 | 0.012816 |
| groq | 1 | 1/2 | 50% | 892.01 | 0.010565 |
| gemini | 2 | 2/2 | 100% | 1621.54 | 0.012017 |
| groq | 2 | 2/2 | 100% | 904.65 | 0.013520 |

Source: repo evidence file `docs/live-prompt-eval.json`, status complete. Only approved aggregate columns are extracted; identifiers and details are omitted. Each model/version received two synthetic cases. This is not a statistically valid model ranking. Groq improved from 1/2 to 2/2 on this tiny sample; Gemini remained 2/2. Usage was estimated in all eight case records, so nominal cost is an accounting estimate, not an invoice.

## Synthetic refund agent — recorded live test

| Scenario | Recorded tool outcome | Meaning |
|---|---|---|
| Lookup | Eligible, delivered false, refunded false, amount ₹249 | Read only; no refund |
| Without confirmation | issue_mock_refund denied: explicit_confirmation_required | Tool enforces consent |
| Explicit confirmation | mock_refunded, synthetic true, amount ₹249 | Mock operation succeeded |
| Duplicate attempt | Lookup returned refunded true; no second refund result recorded | Agent declined an already-refunded order |

Source: repo evidence file `docs/live-refund-demo.json`; synthetic true. Conversation HTTP status was 200 in all four cases. Actual tool result, not response status alone, establishes authorization and outcome. No real money moved. This public summary intentionally omits all trace IDs and synthetic order identifiers.

## Performance — controlled local fixture, not hosted traffic

| Date/run | Completed | Concurrency | p95 gateway overhead (ms) | p95 total (ms) |
|---|---:|---:|---:|---:|
| 23 Dec run 1 | 250/250 | 50 | 46.06 | 247.21 |
| 23 Dec run 2 | 250/250 | 50 | 27.38 | 144.40 |
| 23 Dec run 3 | 250/250 | 50 | 22.42 | 128.68 |
| 22 Dec initial run | 250/250 | 50 | 13.14 | 81.57 |

Sources: [benchmark-dec23.json](benchmark-dec23.json), [benchmark-local.json](benchmark-local.json), [benchmark script](../scripts/benchmark_streams.py). Environment: single-process ASGITransport, memory ledger, simulated upstream SSE, 20 ms delay per provider chunk. All three 23 Dec runs are included, no discarded results. 750/750 completed streams across the three repeats. p95 overhead ranged 22.42–46.06 ms, separate from live model response time. These figures do not establish hosted-network latency, production workload capacity, or provider performance.

## Reproduction and live access

See [walkthrough](WALKTHROUGH.md), [acceptance checklist](ACCEPTANCE.md) and the existing bounded team-key playground. Real provider and production integration tests require the owner's permission, deployment configuration and provider quota. The public evidence mode does not attempt any of those requests.
