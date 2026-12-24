# December 24 checkpoint — paired model replay and isolated ledger tests

## Real gateway shadow replay

[Recorded report](shadow-report.json), produced on December 24 at 08:45 IST, contains four fixed synthetic arithmetic/trivia cases and eight actual HTTP requests through the deployed gateway. The gateway health response was HTTP 200 with two configured providers, PostgreSQL storage and two internal processes, after an initial free-tier 502 and cold-start recovery.

| Observed sample | Gemini (primary) | Groq (shadow) |
| --- | ---: | ---: |
| Direct provider results | 4/4 | 4/4 |
| Exact normalized matches | 4/4 | 4/4 |
| Mean end-to-end latency | 1358.37 ms | 536.59 ms |
| Nominal recorded cost | INR 0.003284 | INR 0.012385 |
| Fallbacks / errors | 0 / 0 | 0 / 0 |

One evaluator team was issued with a bounded INR 1 nominal allowance, 12,000 tokens and 10 requests/minute. No reusable key, raw response content, prompt log or user data is included. The client did not retry or mirror live production traffic. Model calls use a 64-token cap and temperature 0.1 to bypass the deterministic cache; scoring requires an exact normalized match and separately records whether the requested provider actually answered. An upstream fallback does not count toward direct-model accuracy. Gateway accounting is not an invoice. Four tiny cases, fixed primary-first ordering and a sleeping free-tier host are not a reliable speed, quality or cost ranking across general workloads.

Reproduce explicitly with a limited key and the script documented in the README. Fixture tests also check wrong numeric answers, fallback attribution, 429 responses and network errors without leaking response bodies.

## PostgreSQL verification

The regression workflow now provisions a disposable PostgreSQL 16 service, runs both SQL migrations, and invokes the Python suite with a test-only local database URL. The ledger test uses separate connection pools, fifty competing reservations, a shared global ceiling across two different tenants, idempotent settlement and key revocation from another pool. No production database is involved. The hosted multi-instance network performance benchmark remains unverified.

The no-key recruiter walkthrough and live hosted gateway remain unchanged by this evidence/test-only checkpoint.
