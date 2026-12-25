# Day 4 overnight verification (25 December IST)

The benchmark now uses three independent processes (client, gateway and synthetic SSE provider), real loopback TCP connections, full-concurrency warmup, first/final event timing, complete-stream checks, and exact token reconciliation. The script is isolated from real credentials or services. For PostgreSQL, it accepts only the disposable loopback CI database DSN.

| Environment | Measured / warmup | p95 first-event overhead | p95 completion overhead |
|---|---:|---:|---:|
| Local memory, independent processes ([raw samples](benchmark-network-local.json)) | 150/50 | 571.8197 ms | 561.3079 ms |
| Disposable PG16, [push CI](https://github.com/Rahul-1-eng/Tomato-Nexus/actions/runs/51646470612) | 150/50 | 408.8522 ms | 404.2893 ms |
| Disposable PG16, [PR CI](https://github.com/Rahul-1-eng/Tomato-Nexus/actions/runs/51646475013) | 150/50 | 513.1985 ms | 512.0395 ms |
| Disposable PG16, [main CI](https://github.com/Rahul-1-eng/Tomato-Nexus/actions/runs/51646631258) | 150/50 | 325.6484 ms | 322.8948 ms |

All four runs completed and settled 3,400 fixture tokens each (including warmups), with zero outstanding team reservations and no dropped or failed trace deliveries. Each CI workflow ran 25 Python tests (including its disposable PostgreSQL integration) and 18 dashboard tests successfully. Full PostgreSQL samples are preserved as the Actions artifact `disposable-postgres-loopback-sse` in each run.

**Interpretation:** The strict <50 ms network-path target is not met. The earlier three in-process, buffered ASGI test runs (750/750, completion-overhead p95 22.42–46.06 ms) remain valid for that different measurement boundary. Host resources and client connection scheduling differ; the memory and PostgreSQL numbers are not a controlled causal comparison. These tests do not establish hosted production capacity, real-provider latency or a deployment SLA.

The overnight GitHub work occurred on December 25 IST / December 24 UTC. The project requires genuine development on five days; the final morning validation will check the actual history in both time zones. Do not alter timestamps or submit before the fifth verified date unless the organizer confirms an exception.

## Morning concurrency sweep and failure regressions

At the next genuine morning engineering session (Dec 25 UTC and IST), the same script measured the full concurrency curve on a local memory ledger. All streams completed, with exact usage and zero residual reservations.

| Concurrent | Measured / warmup | p95 first overhead | p95 completion overhead | Raw samples |
|---:|---:|---:|---:|---|
| 1 | 3/1 | 50.38 ms | 29.97 ms | [JSON](benchmarks/nexus-morning-1.json) |
| 10 | 30/10 | 70.05 ms | 49.58 ms | [JSON](benchmarks/nexus-morning-10.json) |
| 25 | 75/25 | 162.33 ms | 141.75 ms | [JSON](benchmarks/nexus-morning-25.json) |
| 50 | 150/50 | 396.46 ms | 376.11 ms | [JSON](benchmarks/nexus-morning-50.json) |

The sweep completed 258 measured streams, plus 86 warmups. Completion overhead was under 50 ms at 1 and 10 concurrent requests in this run, but first-event overhead exceeded 50 ms and at 25/50 concurrency the completion target also failed. The single-concurrent sample is too small for an SLA; the higher-load increase indicates a scheduling/contention bottleneck worthy of profiling, not proof of its cause. All levels are reported.

New regression cases confirm that after streaming begins, (1) premature EOF with missing usage settles a conservative estimate and (2) a provider error after reported usage settles exactly that usage. In both cases the client gets a sanitized interruption marker, the gateway never replays/falls back, exactly one partial trace is recorded, and reservations return to zero. No production service, provider, or external database is used in these cases.
