# Verification and walkthrough checklist

Target date: final verification by Dec 26; submission closes Dec 27 at 23:59 IST. Mandatory 20-minute walkthrough link expected within 24 hours of submitting and must be completed within 48 hours of receiving it.

1. M1: unauthenticated request 401; normal and streaming completions, tool-call deltas; verify both real providers independently.
2. M2: primary 429/5xx/timeout, request-scoped chaos, fast/cheap/quality policy and circuit transitions; verify no replay after streaming begins.
3. M3: simultaneous reservations with shared store, exact usage, per-key RPM, zero budget and idempotent settlement.
4. M4: cache hit on safe equivalent deterministic requests, tenant isolation, numbers and negation, TTL, no tools/PII/stochastic cache.
5. M5: redact all four PII categories before provider and logs; Hindi digits; blocked topic; schema repair once.
6. M6: register two prompt versions, variables and eval cases; compare two actual models; promote version without deployment.
7. M7: one trace per request, route, provider, tokens, cost, fallback, latency, cache and team spend; trace loss visible.
8. M8: demonstrate mock lookup and authorized refund through the gateway; idempotence and ownership tests.
9. Load: fifty concurrent SSE requests to a controlled stub; subtract provider wait from gateway work, show raw samples and percentile methodology. Separate real-provider smoke tests from local load tests. Reproduce independent-process TCP SSE benchmark with `python -m scripts.benchmark_network --output /tmp/network.json`; CI additionally uses disposable PostgreSQL. Report both the first-event and completion overhead instead of treating buffered ASGI completion as network TTFT.
10. Walkthrough: explain state synchronization, conservation of budget, circuit half-open and cache safety; discuss what breaks at 10x.
