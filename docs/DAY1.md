# December 22 development checkpoint

## Verified
- 16 local fixture tests passed; one real PostgreSQL adapter test skipped by default.
- Real SQL schema migration on isolated Neon temporary branch passed.
- Synthetic SQL reservation/settlement: 400000 micro-INR reserved and 30 tokens; settlement records 100000 micro-INR and 10 tokens, releases the reservation, and a second settlement updates zero rows.
- Main Tomato Nexus database schema applied. Verification: zero synthetic teams/reservations/traces and one global ledger row. Temporary test branch removed.
- Cloud direct PostgreSQL connection failed at DNS resolution; adapter concurrency test not live-verified.

## Priority for next work
1. Publish new public repository, created after the brief unlocked, then continue real incremental commits.
2. Configure two provider accounts and real price/FX settings via secrets in the host, never GitHub. Confirm model compatibility and provider rate quotas.
3. Make control registry and eval jobs persistent, harden stale reservation recovery and bound global evaluator abuse.
4. Deploy the static frontend separately from gateway. Verify Render cold-start retry and PostgreSQL integration from the host, then verify the exact required evaluation contracts and each provider independently.
5. Add separate trace-worker or event-triggered consumption, durable semantic cache, shadow traffic, A/B routing, MCP analytics and further adversarial tests only after all mandatory requirements work.
6. Run an honest fifty-concurrent-stream load test using controlled upstream latency; report actual p95 gateway overhead, not total provider latency.
7. Ensure Rahul understands the source, verify live URL in an incognito browser and rehearse 20-minute walkthrough.

## Study prompts
- Why does the gateway reserve before a provider call instead of billing afterward?
- Why is a 429 upstream different from a 400 input error?
- What is a half-open circuit? Why allow only one probe?
- When is fallback safe for an SSE stream, and when is it not?
- Why scope cache by team, history and parameters before comparing similarity?
- What happens if Redis or PostgreSQL is slow? Why is the initial global ledger lock a bottleneck?
- How do we prevent an LLM tool call from authorizing a refund?
- Why are local fixtures evidence of logic, but not proof of real provider availability?
