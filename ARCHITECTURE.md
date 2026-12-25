# Architecture and design decisions

```mermaid
flowchart LR
  Client --> Gateway["Gateway · FastAPI, async HTTP"]
  Agent["Refund reference app (separate process)"] --> Gateway
  Gateway --> Policy["Auth + PII + budget reservation"]
  Policy --> Router["Policy router + circuit breaker"]
  Router --> Gemini["Gemini API"]
  Router --> Groq["Groq API"]
  Gateway --> Queue["Bounded nonblocking trace queue"]
  Queue --> TraceWorker["Background worker"]
  Gateway --> Database["PostgreSQL teams, keys, quotas"]
  TraceWorker --> Database
  AdminMCP["Admin-authenticated MCP analytics"] --> Database
  AdminMCP --> Gateway
  Control["Independent control plane + admin frontend"] -.-> Database
  Eval["Queued prompt evaluation runner"] -.-> Gateway
```

## Why FastAPI instead of the initial Go/Python/Next.js proposal?
One language reduces implementation and walkthrough complexity within the five-day deadline. Async HTTPX streams without buffering the entire response. 50-concurrent-stream overhead must be measured independently, not assumed. Services share contracts rather than internal provider secrets.

## Hot path
1. Parse a bounded body; hash team keys for lookup.
2. Apply topic policy and redact sensitive text before provider calls.
3. Reserve the maximum planned cost/tokens for bounded attempts. Release the reservation and settle exactly when provider usage is present; unknown usage receives a conservative estimate flagged in the trace.
4. Sort providers by configured policy; permit one half-open probe after cooldown. Chaos simulates a single request failure without poisoning the global circuit.
5. Before the first SSE event reaches the client, eligible failures can go to another provider. After bytes have been streamed, do not replay the request; report partial failure.
6. Enqueue metadata without blocking the request. No prompts, raw keys, provider response bodies, or tool arguments enter traces.

## Data model
- Tenant, hashed API key, fixed-minute request window.
- Global/team ceilings with spent, reserved, tokens, reserved tokens.
- Reservation ledger (unique ID) for idempotent settlement and concurrency across instances.
- Trace inbox and trace rows contain metadata only.
- Cache namespace hashes team, route, model, prior conversation and request settings before cosine/vector comparison. Fallback responses are never inserted into the primary route cache.
- Prompt registry, datasets and eval jobs have an optional single-worker PostgreSQL registry adapter (migration 002). Queued jobs recover on startup; running jobs become interrupted rather than silently incurring duplicate provider charges. The migration passed an isolated branch insert/promotion test; live registry promotion and two-model evaluation subsequently passed.

## Key trade-offs and remaining risks
- In-memory adapter and cache are process-local; never claim distributed correctness from local tests. PostgreSQL transactions lock the global row then the specific team row, avoiding inconsistent lock ordering. At high traffic the single global row becomes a throughput bottleneck; consider partitioned reservations and Redis scripts after proving correctness.
- A request denied before provider contact does not spend tokens. Upstream missing usage is flagged and conservatively estimated, not represented as exact. Stale reservation handling needs durable reconciliation before production.
- Semantic caching only attempts deterministic, non-stream, non-tool, non-personal, non-dynamic requests. A high similarity threshold, number/negation checks and lexical overlap reduce risk but cannot prove semantic equivalence.
- Schema streaming is explicitly unsupported in this milestone: return a clear 400 rather than expose unvalidated structured output.
- The reference agent uses synthetic orders only. Its server checks customer ownership, refund eligibility and explicit order-specific confirmation; tool-call arguments cannot authorize real money movement.
- The public gateway and loopback control/refund processes can share one Free instance to conserve workspace hours. Each is independently testable and receives only its required credentials; this is not fault-isolated multi-instance production. The permanent evaluation URL must remain available until 31 January, accounting for free-tier cold starts and quotas.

## Official integration references
- Gemini OpenAI-compatible API: https://ai.google.dev/gemini-api/docs/openai
- Groq OpenAI compatibility: https://console.groq.com/docs/openai
- Groq deployed models: https://console.groq.com/docs/models
- Neon plans: https://neon.com/docs/introduction/plans
- Render free services: https://render.com/docs/free

## Read-only analytics boundary
MCP exposes nominal spend by team for the previous IST calendar day, gateway trace metrics, and team budgets. Admin bearer authentication is enforced before the protocol handler. It never returns keys or raw prompts. JSON schema validation disables external resource retrieval; request bodies and nesting are bounded.


## Optional prompt experiments (review-only enhancement)

An authenticated control-plane operator can configure the current active prompt version as control and a distinct challenger with an integer 1–99% split. Only an explicit opaque subject on the existing render endpoint enters the experiment; ordinary render calls stay on the active version. A random experiment identifier plus SHA-256 maps subjects to stable buckets. A percentage change retains buckets; a changed challenger starts a new experiment. Stopping the experiment or promoting a new active version returns rendering to the active version. Configuration persists in the existing registry JSON; subjects and rendered text are not stored by the experiment mechanism. The preview performs no provider call, does not measure live conversion, and does not automatically promote a version.

Evaluation reports retain end-to-end accuracy and additionally provide direct-attributed accuracy, direct case count, fallback, cache and error counts. A response is direct-attributed only when the gateway positively identifies the requested provider, without fallback or cache. Legacy or missing attribution is not silently counted as direct. A null direct score means no direct results.
