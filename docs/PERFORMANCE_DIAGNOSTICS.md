# Concurrent-stream performance diagnosis (review only)

All 12 runs are retained: 1680 measured synthetic SSE streams and 560 warmups. Each run verifies all streams complete, exact tokens and zero residual reservations or trace loss. No real providers, production databases, or hosted endpoints are used. The submitted runtime and main branch are unchanged.

## Instrumentation and comparison

Three independent processes share the local Linux monotonic clock. The fixture ASGI observer records gateway ingress and egress for each correlated stream, while the upstream records receive, first and final event production, and the client records send/receive. The gateway-boundary estimate is the per-request sum of gateway-ingress-to-upstream-receive plus upstream-event-to-gateway-egress; it includes real loopback transport and process scheduling. It is not pure CPU time. Client ingress/egress intervals are separate, and independent percentiles must not be summed. Clock order and additive consistency have dedicated tests.

| Run | 50 unless noted | Client pools | Gateway pools | p95 completion overhead | p95 client→gateway | p95 gateway boundary (completion) |
|---|---:|---|---:|---:|---:|---:|
| [nexus-stages-10](benchmarks/stage-diagnostics/nexus-stages-10.json.gz) | 10 | shared | 1 | 55.84 ms | 27.35 ms | not aggregated |
| [nexus-stages-50](benchmarks/stage-diagnostics/nexus-stages-50.json.gz) | 50 | shared | 1 | 409.19 ms | 388.77 ms | not aggregated |
| [nexus-pool-per-lane-0](benchmarks/stage-diagnostics/nexus-pool-per-lane-0.json.gz) | 50 | per-lane | 1 | 170.33 ms | 39.74 ms | 137.67 ms |
| [nexus-pool-per-lane-1](benchmarks/stage-diagnostics/nexus-pool-per-lane-1.json.gz) | 50 | per-lane | 1 | 188.13 ms | 68.52 ms | 151.83 ms |
| [nexus-pool-shared-0](benchmarks/stage-diagnostics/nexus-pool-shared-0.json.gz) | 50 | shared | 1 | 447.87 ms | 430.36 ms | 13.47 ms |
| [nexus-pool-shared-1](benchmarks/stage-diagnostics/nexus-pool-shared-1.json.gz) | 50 | shared | 1 | 425.94 ms | 397.63 ms | 9.84 ms |
| [nexus-shards-1-0](benchmarks/stage-diagnostics/nexus-shards-1-0.json.gz) | 50 | per-lane | 1 | 188.46 ms | 48.12 ms | 154.21 ms |
| [nexus-shards-1-1](benchmarks/stage-diagnostics/nexus-shards-1-1.json.gz) | 50 | per-lane | 1 | 164.26 ms | 39.38 ms | 141.53 ms |
| [nexus-shards-4-0](benchmarks/stage-diagnostics/nexus-shards-4-0.json.gz) | 50 | per-lane | 4 | 174.42 ms | 38.78 ms | 126.24 ms |
| [nexus-shards-4-1](benchmarks/stage-diagnostics/nexus-shards-4-1.json.gz) | 50 | per-lane | 4 | 250.02 ms | 62.31 ms | 198.70 ms |
| [nexus-shards-8-0](benchmarks/stage-diagnostics/nexus-shards-8-0.json.gz) | 50 | per-lane | 8 | 177.10 ms | 50.87 ms | 139.29 ms |
| [nexus-shards-8-1](benchmarks/stage-diagnostics/nexus-shards-8-1.json.gz) | 50 | per-lane | 8 | 159.26 ms | 39.89 ms | 137.05 ms |

The original shared load-generator pool contributes large client-to-gateway delay (p95 ~398–430 ms in the repeated 50-concurrent runs). One warmed client pool per lane reduces this interval and makes the gateway-to-provider segment the largest observed boundary component. This is a load-generator comparison, not a production speedup. Partitioning the gateway's fixed upstream connections into 4 or 8 independent clients is now available as an opt-in review setting; in two repeated per-lane comparisons its performance is variable and not consistently better. Keep the default one pool. The strict <50 ms full network-path target remains unmet at 50 concurrent requests.

## Reproduce

```sh
python -m scripts.benchmark_network --client-pool shared --gateway-pools 1 --output /tmp/shared.json
python -m scripts.benchmark_network --client-pool per-lane --gateway-pools 1 --output /tmp/lane.json
python -m scripts.benchmark_network --client-pool per-lane --gateway-pools 4 --output /tmp/lane-4.json
python -m scripts.benchmark_network --client-pool per-lane --gateway-pools 8 --output /tmp/lane-8.json
```

Raw measurements are losslessly gzip-compressed; `gzip -dc <report>.json.gz` restores the full JSON. [Machine-readable summaries](benchmarks/stage-diagnostics/summary.json) preserve all runs, including negative results. Earlier pre-instrumentation ASGI and TCP measurements remain documented separately.
