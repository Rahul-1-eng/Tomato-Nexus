# India AI Open · Round 2 submission handoff

**Project:** Tomato Nexus — resilient, cost-aware multi-model LLM gateway  
**Track:** AI Engineer / Scale  
**Participant:** Rahul Kumar Sahoo, IIT Patna  
**Repository:** https://github.com/Rahul-1-eng/Tomato-Nexus  
**Live app (submit this):** https://tomato-nexus.vercel.app/  
**Direct gateway/API:** https://tomato-nexus-gateway.onrender.com/  
**No-key evaluator walkthrough:** https://tomato-nexus.vercel.app/#recruiter-demo

## Short project description

Tomato Nexus gives product teams a single OpenAI-compatible gateway for Gemini and Groq. It routes requests according to cost, speed or quality, applies request-scoped failure recovery, reserves team/global budgets atomically, redacts sensitive data, validates structured responses, and tracks metadata-only traces. A prompt registry and small evaluation lab support version comparison and promotion. A separate mock refund agent demonstrates tool calling with explicit authorization, ownership validation and idempotent state changes, without contacting a payment provider.

## Evidence you can reproduce

| Capability | Recorded result | Scope |
|---|---|---|
| Live model gateway and SSE | 10/10 initial live checks; 9/9 later bounded release checks | Real deployed Gemini/Groq calls; fixed synthetic prompts |
| Paired model replay | 4/4 exact normalized matches per model; eight direct responses | Small synthetic sample, not a general model ranking |
| Prompt versions | Groq observed 1/2 to 2/2; Gemini 2/2 each | Two cases, two versions, no statistical significance |
| Resilient streaming | All 750/750 simulated streams in three repeated 50-concurrent runs | In-process ASGI, memory store, synthetic provider; p95 overhead 22.42–46.06 ms; not network/provider SLA |
| Real loopback SSE | 150/150 measured and 50 warmup streams; 3,400 tokens accounted; zero residual reservations; p95 first/completion overhead 571.82/561.31 ms | Three independent processes, warmed HTTP pools, memory ledger, synthetic upstream; misses <50 ms target |
| Real TCP with disposable PostgreSQL | Three CI runs, each 150 measured + 50 warmup requests, 3,400 tokens settled, no residual reservation/trace failures; completion p95 322.89–512.04 ms | Synthetic upstream; <50 ms target not met |
| Morning concurrency sweep | 258/258 measured streams across 1, 10, 25 and 50 concurrent requests; p95 completion 29.97/49.58/141.75/376.11 ms; exact settlement | Synthetic TCP, memory ledger; target still not met at 50 |
| Interrupted SSE | Two new cases: premature EOF and provider error following usage, both no replay, partial trace, zero residual reservations | Controlled regression only |
| Transactional accounting | Competing reservations across two PostgreSQL pools, shared global cap, duplicate settlement, key revocation verified | Disposable PostgreSQL CI, not deployed multi-instance load |
| Semantic cache and safety | Identical/paraphrased prompts hit cache; tenant isolation, recovery and PII guard tests | Real cache smoke plus controlled regression; approximate similarity is not proof of equivalence |
| Safe tool calling | Synthetic lookup, unconfirmed denial, confirmed mock refund, duplicate prevention | No real payment or customer data |
| Read-only analytics | Protected MCP protocol handshake and three tools | Authenticated local test; live unauthenticated denial verified |

Evidence links: [Acceptance checklist](ACCEPTANCE.md), [Architecture](../ARCHITECTURE.md), [Recorded live smoke](live-smoke.json), [Release smoke](live-dec23.json), [Prompt evaluation](live-prompt-eval.json), [Paired replay](shadow-report.json), [Controlled stream benchmarks](benchmark-dec23.json), [TCP loopback benchmark](benchmark-network-local.json), [Day 4 CI evidence](DAY4.md), [Public demo evidence](public-demo-evidence.md), [AI usage](../AI_USAGE.md).

## Submission checklist

1. Confirm the repository is public, the final main commit is green and the live app opens. The Vercel dashboard is independent of gateway availability; Render Free may still take a minute to wake for live API requests.
2. Confirm **five genuine development days** in the actual commit history before submission. Genuine development has occurred December 22–25; verify the morning commit and the fifth distinct date (December 26 or later, in both UTC and IST) before submitting. The development-day requirement is not satisfied on December 25. Never change dates, create empty commits or claim eligibility early. If an earlier submission is unavoidable, ask the organizer whether it is permitted and whether changes after submission count.
3. Enter the public repository and live app links in the official Round 2 portal. Do not include admin/provider keys in the submission, README, video or chat. A private limited evaluator team key can be issued if the authorized evaluator specifically needs a live request.
4. Submit no later than **27 December 2026, 11:59 PM IST**. The official email says the 20-minute AccioMatrix walkthrough link arrives within 24 hours after submission and must be completed within 48 hours of receiving it. The walkthrough is mandatory for ranking.
5. Prepare a laptop, camera and microphone; review the [walkthrough](WALKTHROUGH.md) and understand why each safeguard exists. Be candid about free-tier cold starts, small datasets, simulated benchmark workloads, and outstanding deployed performance validation. Do not present synthetic tests as production traffic or real financial transactions.

## 90-second opening

"Tomato Nexus addresses the cost, reliability and governance challenge of multiple product teams integrating different AI models independently. Instead of exposing provider keys and budgets to every application, we expose a single compatible gateway with scoped team keys and policy-based routing. We reserve the worst-case request budget before sending upstream, settle against observed usage afterward, and avoid replay once streaming output has started. Then we expose prompt version evaluations, privacy-safe traces and a synthetic refund agent to show how those controls work together. We’ve demonstrated actual Gemini and Groq requests, a real request-scoped failover, and isolated PostgreSQL tests for concurrent reservations. Our 50-concurrent stream results are controlled local fixtures, not a production performance claim. The next step is independently deployed instances and measured network load against production-appropriate infrastructure."

## Trade-offs to be ready to explain

- A global locked accounting row makes budget correctness straightforward; high throughput needs partitioned reservations without losing the global ceiling.
- A deterministic semantic cache can save cost, but similarity can be wrong; tenant isolation, number/negation checks, tool and sensitive-input exclusions are critical.
- A fallback is safe only before streaming begins; once an answer was partially delivered, report interruption rather than duplicate or splice a different model response.
- Model ranking requires larger representative datasets, randomized ordering and repeatable measurements; a handful of cases is useful for regression, not for inferring overall quality.
- Public walkthrough is recorded/read-only; actual requests use a scoped key and finite nominal spend and token ceilings. Admin and provider keys remain separate.
