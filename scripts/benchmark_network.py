"""Loopback HTTP SSE benchmark. No internet/provider credentials. Optional CI-only DB.

Run from repository root: python -m scripts.benchmark_network --output /tmp/network.json
CI uses --postgres with the exact disposable local test DSN.
"""
import argparse
import asyncio
from contextlib import asynccontextmanager, AsyncExitStack
from datetime import datetime, timezone
import json
import logging
import multiprocessing as mp
import os
from pathlib import Path
import platform
import math
import socket
import time
from urllib.parse import urlparse

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
from nexus.config import Provider, Settings
from nexus.gateway import create_app
from scripts.benchmark_streams import percentile


def disposable_database():
    dsn = os.environ.get("NEXUS_TEST_DATABASE_URL", "")
    u = urlparse(dsn)
    if (u.scheme != "postgresql" or u.hostname != "127.0.0.1" or u.port != 5432
            or u.path != "/nexus_test" or u.username != "nexus_test" or u.password != "nexus_test"
            or u.query or u.fragment):
        raise RuntimeError("PostgreSQL benchmark requires the disposable local CI database")
    return dsn


def provider_app(delay):
    samples = {}
    upstream = FastAPI()

    @upstream.post("/chat/completions")
    async def completion(request: Request):
        body = await request.json()
        rid = body["messages"][0]["content"]
        if rid in samples:
            raise RuntimeError("duplicate upstream request")
        started = time.perf_counter()
        samples[rid] = {"start": started}

        async def generate():
            await asyncio.sleep(delay)
            samples[rid]["first"] = time.perf_counter()
            yield 'data: {"choices":[{"index":0,"delta":{"content":"hello"}}]}\n\n'
            await asyncio.sleep(delay)
            samples[rid]["done"] = time.perf_counter()
            yield 'data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":5}}\n\ndata: [DONE]\n\n'
        return StreamingResponse(generate(), media_type="text/event-stream")

    @upstream.get("/fixture-samples")
    async def fixture_samples():
        return samples

    return upstream


class StageProbe:
    """Fixture-only ASGI timing. perf_counter is a common local-host clock on Python 3.12/Linux."""
    def __init__(self, app, samples):
        self.app, self.samples = app, samples

    async def __call__(self, scope, receive, send):
        if scope["type"]!="http" or scope.get("path")!="/v1/chat/completions":
            return await self.app(scope, receive, send)
        headers=dict(scope.get("headers", []))
        rid=headers.get(b"x-fixture-id",b"").decode("ascii","strict")
        if not rid.startswith(("sample-","warmup-")) or rid in self.samples:
            raise RuntimeError("Missing/duplicate fixture correlation ID")
        times=self.samples[rid]={"ingress":time.perf_counter()}
        async def measured_send(message):
            if message["type"]=="http.response.body":
                body=message.get("body",b"")
                if b'"content":"hello"' in body:
                    times["first_send"]=time.perf_counter()
                if b"data: [DONE]" in body:
                    times["done_send"]=time.perf_counter()
            await send(message)
        return await self.app(scope, receive, measured_send)


def stage_sample(rid, start, first, done, provider, gateway):
    # Per-sample additive decomposition; not the sum of independent percentiles.
    stamp=[start,gateway["ingress"],provider["start"],provider["first"],gateway["first_send"],first]
    tail=[provider["done"],gateway["done_send"],done]
    if not all(math.isfinite(t) for t in stamp+tail) or any(a>b for a,b in zip(stamp,stamp[1:])) or any(a>b for a,b in zip(tail,tail[1:])) or provider["first"]>provider["done"] or gateway["first_send"]>gateway["done_send"]:
        raise RuntimeError("Invalid local timestamp ordering")
    ms=lambda n: round(n*1000,4)
    return {"sample":rid,"client_first_ms":ms(first-start),
            "provider_first_ms":ms(provider["first"]-provider["start"]),
            "first_overhead_ms":ms((first-start)-(provider["first"]-provider["start"])),
            "client_done_ms":ms(done-start),
            "provider_done_ms":ms(provider["done"]-provider["start"]),
            "done_overhead_ms":ms((done-start)-(provider["done"]-provider["start"])),
            "client_to_gateway_ms":ms(gateway["ingress"]-start),
            "gateway_to_provider_ms":ms(provider["start"]-gateway["ingress"]),
            "provider_first_to_gateway_ms":ms(gateway["first_send"]-provider["first"]),
            "gateway_first_to_client_ms":ms(first-gateway["first_send"]),
            "provider_done_to_gateway_ms":ms(gateway["done_send"]-provider["done"]),
            "gateway_done_to_client_ms":ms(done-gateway["done_send"]),
            "gateway_first_boundary_ms":ms((provider["start"]-gateway["ingress"])+(gateway["first_send"]-provider["first"])),
            "gateway_done_boundary_ms":ms((provider["start"]-gateway["ingress"])+(gateway["done_send"]-provider["done"]))}


def gateway_app(provider_url, db, gateway_pools):
    fixture = Provider("fixture", provider_url, "fixture", "fixture-model", 1_000_000, 1_000_000, 0, 0)
    app = create_app(Settings((fixture,), True, "local-only", global_token_budget=20_000_000,
                              database_url=db,upstream_pool_shards=gateway_pools),
                     transport_factory=lambda i:httpx.AsyncHTTPTransport(trust_env=False, limits=httpx.Limits(
                         max_connections=64//gateway_pools, max_keepalive_connections=64//gateway_pools)))

    timings={}
    @app.get("/fixture-timings")
    async def fixture_timings(request:Request):
        if not await app.state.store.authenticate(request.headers["authorization"].removeprefix("Bearer ")):
            raise RuntimeError("Fixture team missing")
        return timings
    app.router.routes.insert(0, app.router.routes.pop())
    # This diagnostic exists only in the benchmark process, never the deployed app.
    @app.get("/fixture-accounting")
    async def accounting(request: Request):
        await asyncio.wait_for(app.state.traces.queue.join(), timeout=30)
        team = await app.state.store.authenticate(request.headers["authorization"].removeprefix("Bearer "))
        if not team:
            raise RuntimeError("Fixture team missing")
        traces = app.state.traces
        return {"tokens": team.tokens, "reserved_tokens": team.reserved_tokens,
                "reserved": team.reserved, "dropped": traces.dropped,
                "persist_failed": getattr(traces, "persist_failed", 0)}
    app.router.routes.insert(0, app.router.routes.pop())
    return StageProbe(app,timings)


def serve_child(kind, args, sock, stop, ready):
    async def run_server():
        logging.getLogger("httpx").setLevel(logging.WARNING)
        app = provider_app(*args) if kind == "provider" else gateway_app(*args)
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False,
                                               timeout_graceful_shutdown=5))
        async def watch():
            while not stop.is_set():
                if server.started:
                    ready.set()
                await asyncio.sleep(.025)
            server.should_exit = True
        watcher = asyncio.create_task(watch())
        try:
            await server.serve(sockets=[sock])
        finally:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)
    asyncio.run(run_server())


@asynccontextmanager
async def server(kind, *args):
    # Independent provider and gateway processes; each has its own event loop.
    ctx = mp.get_context("spawn")
    stop, ready = ctx.Event(), ctx.Event()
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(256)
    port = sock.getsockname()[1]
    process = ctx.Process(target=serve_child, args=(kind, args, sock, stop, ready))
    process.start()
    sock.close()
    try:
        for _ in range(400):
            if ready.is_set():
                break
            if not process.is_alive():
                raise RuntimeError(f"{kind} exited before readiness")
            await asyncio.sleep(.025)
        else:
            raise RuntimeError(f"{kind} readiness timed out")
        yield f"http://127.0.0.1:{port}"
    finally:
        stop.set()
        await asyncio.to_thread(process.join, 15)
        if process.is_alive():
            process.terminate()
            await asyncio.to_thread(process.join, 5)
            if process.is_alive():
                process.kill()
                await asyncio.to_thread(process.join, 5)
            raise RuntimeError(f"{kind} did not shut down cleanly")
        if process.exitcode != 0:
            raise RuntimeError(f"{kind} exited with {process.exitcode}")
        process.close()


async def run(concurrency=50, rounds=3, delay=.02, postgres=False, client_pool="shared",gateway_pools=1):
    if not 1 <= concurrency <= 50 or not 1 <= rounds <= 5 or not 0 <= delay <= .5:
        raise ValueError("bounded benchmark: concurrency 1–50, rounds 1–5, delay <=500ms")
    if gateway_pools not in {1,2,4,8}:
        raise ValueError("Gateway pools must be 1, 2, 4 or 8")
    if client_pool not in {"shared","per-lane"}:
        raise ValueError("Unknown client pool strategy")
    if os.getenv("NEXUS_MANAGE_CHILDREN", "").lower() == "true":
        raise RuntimeError("Disable child services for the isolated benchmark")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    db = disposable_database() if postgres else ""
    measurements = []
    async with server("provider", delay) as provider_url:
        async with server("gateway", provider_url, db,gateway_pools) as gateway_url:
            async with AsyncExitStack() as stack:
                client=await stack.enter_async_context(httpx.AsyncClient(base_url=gateway_url, trust_env=False, timeout=45,
                                         limits=httpx.Limits(max_connections=64,max_keepalive_connections=64)))
                if client_pool=="per-lane":
                    clients=[await stack.enter_async_context(httpx.AsyncClient(base_url=gateway_url,trust_env=False,timeout=45,
                        limits=httpx.Limits(max_connections=1,max_keepalive_connections=1))) for _ in range(concurrency)]
                else:
                    clients=[client]*concurrency
                response = await client.post("/api/admin/teams", headers={"Authorization":"Bearer local-only"}, json={"rpm":600,"token_budget":10_000_000,"budget_inr":100})
                response.raise_for_status()
                key = response.json()["api_key"]
                headers = {"Authorization":"Bearer " + key}

                async def one(rid,lane):
                    start = time.perf_counter()
                    first = None
                    done = None
                    usage = None
                    event_count = 0
                    async with clients[lane].stream("POST", "/v1/chat/completions", headers=headers|{"X-Fixture-ID":rid},
                          json={"model":"auto","stream":True,"max_tokens":16,
                                "messages":[{"role":"user","content":rid}]}) as result:
                        if result.status_code != 200 or result.headers.get("x-nexus-provider") != "fixture":
                            raise RuntimeError(f"Unexpected fixture status {result.status_code}")
                        async for line in result.aiter_lines():
                            if not line.startswith("data: "):
                                continue
                            event_count += 1
                            content = line[6:]
                            if content == "[DONE]":
                                done = time.perf_counter()
                                continue
                            event = json.loads(content)
                            if event.get("error"):
                                raise RuntimeError("Interrupted fixture stream")
                            if event.get("usage"):
                                usage = event["usage"]
                            elif first is None and event["choices"][0]["delta"]["content"] == "hello":
                                first = time.perf_counter()
                    if first is None or done is None or usage != {"prompt_tokens":12,"completion_tokens":5} or event_count != 3:
                        raise RuntimeError("Incomplete SSE fixture")
                    return rid, start, first, done

                # Warm both connection pools at the actual measured concurrency.
                await asyncio.gather(*(one(f"warmup-{i}",i) for i in range(concurrency)))
                raw = []
                for j in range(rounds):
                    raw.extend(await asyncio.gather(*(one(f"sample-{j}-{i}",i) for i in range(concurrency))))
                audit = await client.get("/fixture-accounting", headers=headers)
                audit.raise_for_status()
                team = audit.json()
                expected = (len(raw)+concurrency)*17
                if team != {"tokens": expected, "reserved_tokens": 0, "reserved": 0,
                            "dropped": 0, "persist_failed": 0}:
                    raise RuntimeError("Fixture accounting/settlement mismatch")
                async with httpx.AsyncClient(trust_env=False, timeout=10) as check:
                    report = await check.get(provider_url+"/fixture-samples")
                    report.raise_for_status()
                    samples = report.json()
                if len(samples) != len(raw)+concurrency:
                    raise RuntimeError("Upstream sample count mismatch")
                g=await client.get("/fixture-timings",headers=headers)
                g.raise_for_status()
                timing=g.json()
                if set(samples)!=set(timing):
                    raise RuntimeError("Gateway and upstream timing correlation mismatch")
                for rid,start,first,done in raw:
                    measurements.append(stage_sample(rid,start,first,done,samples[rid],timing[rid]))
    return {"timestamp_utc":datetime.now(timezone.utc).isoformat(),"python":platform.python_version(),
            "environment":"three independent processes, real loopback TCP HTTP SSE, warmed pools, "+("disposable PostgreSQL ledger" if postgres else "memory ledger")+", synthetic SSE provider",
            "client_pool":client_pool,"gateway_pools":gateway_pools,"concurrency":concurrency,"rounds":rounds,"completed":len(measurements),"warmup":concurrency,
            "provider_delay_per_chunk_ms":delay*1000,"accounted_tokens_including_warmup":expected,
            "p95_client_first_ms":percentile([m["client_first_ms"] for m in measurements],.95),
            "p95_first_overhead_ms":percentile([m["first_overhead_ms"] for m in measurements],.95),
            "p95_client_done_ms":percentile([m["client_done_ms"] for m in measurements],.95),
            "p95_done_overhead_ms":percentile([m["done_overhead_ms"] for m in measurements],.95),
            "p95_stage_ms":{k:percentile([m[k] for m in measurements],.95) for k in
              ("client_to_gateway_ms","gateway_to_provider_ms","provider_first_to_gateway_ms","gateway_first_to_client_ms","provider_done_to_gateway_ms","gateway_done_to_client_ms","gateway_first_boundary_ms","gateway_done_boundary_ms")},
            "measurement_note":"Stages are local same-host wall-clock intervals, including process/HTTP scheduling; independent stage percentiles must not be summed.",
            "raw_samples":measurements}


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--concurrency",type=int,default=50)
    parser.add_argument("--rounds",type=int,default=3)
    parser.add_argument("--delay-ms",type=float,default=20)
    parser.add_argument("--postgres",action="store_true")
    parser.add_argument("--client-pool",choices=("shared","per-lane"),default="shared")
    parser.add_argument("--gateway-pools",type=int,choices=(1,2,4,8),default=1)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    data=asyncio.run(run(args.concurrency,args.rounds,args.delay_ms/1000,args.postgres,args.client_pool,args.gateway_pools))
    args.output.write_text(json.dumps(data,indent=2)+"\n")
    print(json.dumps({k:v for k,v in data.items() if k!="raw_samples"},indent=2))
