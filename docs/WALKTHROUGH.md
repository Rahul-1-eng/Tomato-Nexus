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

Practice explaining: fixed-window rate limiting; deadlock prevention; duplicate settlement; what happens when an SSE stream breaks; why cache similarity is not proof of correctness; what happens if the database is unavailable; how to limit costs and evaluate models fairly. If a production feature has not passed real-provider testing, say so.
