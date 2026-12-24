"""Reproducible controlled-provider benchmark (does not contact any real provider).
Run from the repo root: python -m scripts.benchmark_streams --output docs/benchmark-local.json
"""
import argparse
import asyncio
import json
import math
import platform
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from nexus.config import Provider, Settings
from nexus.gateway import create_app


def percentile(values, p):
    return sorted(values)[max(0, math.ceil(len(values)*p)-1)]


class StubStream(httpx.AsyncByteStream):
    def __init__(self, request_id, started, samples, delay):
        self.request_id, self.started, self.samples, self.delay = request_id, started, samples, delay

    async def __aiter__(self):
        await asyncio.sleep(self.delay)
        self.samples[self.request_id]["first"] = (time.perf_counter()-self.started)*1000
        yield b'data: {"choices":[{"index":0,"delta":{"content":"hello"}}]}\n\n'
        await asyncio.sleep(self.delay)
        self.samples[self.request_id]["total"] = (time.perf_counter()-self.started)*1000
        yield b'data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":5}}\n\ndata: [DONE]\n\n'


async def run(concurrency, rounds, delay):
    samples, measurements = {}, []
    provider = Provider("stub", "https://fixture.invalid", "fixture", "stub-model", 1_000_000, 1_000_000, 0, 0)

    async def upstream(req):
        rid = json.loads(req.content)["messages"][0]["content"]
        samples[rid] = {}
        return httpx.Response(200, stream=StubStream(rid, time.perf_counter(), samples, delay),
                              headers={"content-type":"text/event-stream"})

    app = create_app(Settings((provider,), True, "benchmark", global_token_budget=20_000_000),
                     httpx.MockTransport(upstream))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://benchmark") as client:
            r = await client.post("/api/admin/teams", headers={"Authorization":"Bearer benchmark"}, json={"rpm":600,"token_budget":10_000_000,"budget_inr":100})
            r.raise_for_status()
            headers = {"Authorization":"Bearer "+r.json()["api_key"]}
            async def one(i):
                begin = time.perf_counter()
                response = await client.post("/v1/chat/completions", headers=headers,
                    json={"model":"auto","stream":True,"max_tokens":16,"messages":[{"role":"user","content":i}]})
                total = (time.perf_counter()-begin)*1000
                if response.status_code != 200 or "data: [DONE]" not in response.text or "hello" not in response.text:
                    raise RuntimeError(f"Stream failed: {response.status_code} {response.text[:100]}")
                # Client ASGITransport buffers SSE; this is completion overhead, not network TTFT.
                elapsed = samples[i]["total"]
                return {"request_id":i,"total_ms":round(total,4),
                        "provider_elapsed_ms":round(elapsed,4),
                        "overhead_ms":round(max(0,total-elapsed),4)}
            await asyncio.gather(*(one(f"warmup-{i}") for i in range(5)))
            for j in range(rounds):
                measurements.extend(await asyncio.gather(*(one(f"round-{j}-{i}") for i in range(concurrency))))
            await app.state.traces.queue.join()
            stats=app.state.traces.stats()
    overhead=[m["overhead_ms"] for m in measurements]
    return {"timestamp_utc":datetime.now(timezone.utc).isoformat(),"python":platform.python_version(),
            "environment":"single process ASGITransport; memory ledger; simulated upstream SSE",
            "concurrency":concurrency,"rounds":rounds,"requests":len(measurements),
            "provider_delay_per_chunk_ms":delay*1000,"completed":len(measurements),
            "p50_overhead_ms":percentile(overhead,.5),"p95_overhead_ms":percentile(overhead,.95),
            "p95_total_ms":percentile([m["total_ms"] for m in measurements],.95),
            "p95_under_50_ms":percentile(overhead,.95)<50,
            "trace_errors_including_warmup":stats["error_rate"],"raw_samples":measurements}


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--concurrency",type=int,default=50)
    parser.add_argument("--rounds",type=int,default=5)
    parser.add_argument("--delay-ms",type=float,default=20)
    parser.add_argument("--output",type=Path,default=Path("docs/benchmark-local.json"))
    args=parser.parse_args()
    if not 1<=args.concurrency<=100 or not 1<=args.rounds<=5 or args.delay_ms<0:
        parser.error("Use concurrency 1–100, rounds 1–5, nonnegative delay")
    result=asyncio.run(run(args.concurrency,args.rounds,args.delay_ms/1000))
    args.output.write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k!="raw_samples"},indent=2))
