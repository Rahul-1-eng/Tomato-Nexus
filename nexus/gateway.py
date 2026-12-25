from contextlib import asynccontextmanager
from dataclasses import asdict
from decimal import Decimal, InvalidOperation
import asyncio
import hmac
import itertools
import json
import os
import secrets
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
import httpx
from jsonschema import Draft202012Validator
from referencing import Registry
from referencing.exceptions import NoSuchResource

from .config import Settings, settings_from_env
from .cache import SemanticCache, GeminiEmbedder, context_key
from .guards import contains_blocked, protect
from .providers import Router, events, extract_usage, open_response, provider_payload, transient
from .store import LimitError, MemoryStore
from .postgres_store import PostgresStore
from .traces import Trace, TracePipeline, PostgresTracePipeline
from .mcp_analytics import create_mcp

MAX_BODY = 64 * 1024
MAX_TOKENS = 4096


class GatewayError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message


def error(status, code, message):
    headers = {"Retry-After": "60"} if status == 429 else {}
    return JSONResponse({"error": {"message": message, "type": code, "code": code}},
                        status_code=status, headers=headers)


async def get_json(request):
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > MAX_BODY:
            raise GatewayError(413, "request_too_large", "Request exceeds 64 KiB")
    try:
        def reject_constant(value):
            raise ValueError("Nonfinite JSON number")
        result = json.loads(raw or b"{}", parse_constant=reject_constant)
    except (ValueError, UnicodeError, RecursionError):
        raise GatewayError(400, "invalid_json", "Invalid JSON body") from None
    if not isinstance(result, dict):
        raise GatewayError(400, "invalid_request", "Expected a JSON object")
    # Bound nested structures before recursive redaction or schema processing.
    stack = [(result, 0)]
    while stack:
        value, depth = stack.pop()
        if depth > 32:
            raise GatewayError(400, "invalid_request", "JSON nesting exceeds 32 levels")
        if isinstance(value, dict):
            stack.extend((v, depth + 1) for v in value.values())
        elif isinstance(value, list):
            stack.extend((v, depth + 1) for v in value)
    return result


def bearer(request):
    value = request.headers.get("authorization", "")
    return value[7:] if value.lower().startswith("bearer ") else ""


def validate_chat(body):
    if not isinstance(body.get("model"), str) or not body["model"] or len(body["model"]) > 128:
        raise GatewayError(400, "invalid_model", "model must be a nonempty string")
    messages = body.get("messages")
    if not isinstance(messages, list) or not 1 <= len(messages) <= 64:
        raise GatewayError(400, "invalid_messages", "messages must contain 1–64 messages")
    for message in messages:
        if not isinstance(message, dict) or not isinstance(message.get("role"), str) or message.get("role") not in {
            "system", "developer", "user", "assistant", "tool"
        }:
            raise GatewayError(400, "invalid_message", "Invalid message role or shape")
        if "content" not in message and not message.get("tool_calls"):
            raise GatewayError(400, "invalid_message", "Message content is required")
        content = message.get("content")
        if content is not None and not isinstance(content, str):
            raise GatewayError(400, "unsupported_content", "This version supports text and function calls only")
        if content is None and (message["role"] != "assistant" or not message.get("tool_calls")):
            raise GatewayError(400, "invalid_message", "Null content requires assistant tool calls")
    stream = body.get("stream", False)
    if not isinstance(stream, bool) or body.get("n", 1) != 1:
        raise GatewayError(400, "invalid_request", "stream must be boolean and n must be 1")
    cap = body.get("max_completion_tokens", body.get("max_tokens", 256))
    if isinstance(cap, bool) or not isinstance(cap, int) or not 1 <= cap <= MAX_TOKENS:
        raise GatewayError(400, "invalid_tokens", f"max_tokens must be between 1 and {MAX_TOKENS}")
    if "tools" in body:
        tools = body["tools"]
        if not isinstance(tools, list) or len(tools) > 16 or any(
            not isinstance(tool, dict) or tool.get("type") != "function" or not isinstance(tool.get("function"), dict)
            for tool in tools
        ):
            raise GatewayError(400, "invalid_tools", "Only bounded function tool declarations are supported")
    return messages, stream, cap


def schema_validator(response_format):
    if response_format is None:
        return None
    if not isinstance(response_format, dict) or response_format.get("type") not in ("text", "json_object", "json_schema"):
        raise GatewayError(400, "invalid_schema", "Invalid response format")
    if response_format["type"] != "json_schema":
        return None
    wrapper = response_format.get("json_schema")
    schema = wrapper.get("schema") if isinstance(wrapper, dict) else None
    if not isinstance(schema, dict):
        raise GatewayError(400, "invalid_schema", "JSON schema object required")
    # Do not resolve remote references from user-controlled schema documents.
    def safe(node):
        if isinstance(node, dict):
            return all((k not in {"$ref", "$dynamicRef", "$recursiveRef"} or isinstance(v, str) and v.startswith("#")) and safe(v)
                       for k, v in node.items())
        if isinstance(node, list):
            return all(map(safe, node))
        return True
    if not safe(schema):
        raise GatewayError(400, "invalid_schema", "External schema references are disabled")
    try:
        Draft202012Validator.check_schema(schema)
    except Exception:
        raise GatewayError(400, "invalid_schema", "Invalid JSON schema") from None
    # Defense in depth: even a relative reference under a user supplied $id
    # cannot trigger a filesystem or network request.
    def no_external_resource(uri):
        raise NoSuchResource(ref=uri)
    return Draft202012Validator(schema, registry=Registry(retrieve=no_external_resource))


def valid_schema_response(payload, validator):
    if validator is None:
        return True
    try:
        text = payload["choices"][0]["message"]["content"]
        return validator.is_valid(json.loads(text))
    except (KeyError, IndexError, ValueError, TypeError, RecursionError, NoSuchResource):
        return False


def create_app(settings: Settings, transport=None, embedder=None, transport_factory=None):
    shards=settings.upstream_pool_shards
    if type(shards) is not int or shards not in {1,2,4,8}:
        raise ValueError("UPSTREAM_POOL_SHARDS must be 1, 2, 4 or 8")
    if transport is not None and (shards!=1 or transport_factory is not None):
        raise ValueError("A single injected transport cannot be shared across client pools")
    args = (settings.max_teams, settings.global_budget_micro_inr, settings.global_token_budget)
    store = PostgresStore(settings.database_url, *args) if settings.database_url else MemoryStore(*args)
    router = Router(settings.providers)
    traces = PostgresTracePipeline(store) if settings.database_url else TracePipeline()
    cache = SemanticCache(settings.cache_threshold, settings.cache_ttl)
    if embedder is None and settings.embedding_model:
        gemini = next((p for p in settings.providers if p.name == "gemini"), None)
        if gemini and settings.embedding_price_micro >= 0:
            embedder = GeminiEmbedder(gemini, settings.embedding_model, settings.embedding_price_micro)

    mcp, mcp_app = create_mcp(store,traces,settings)

    @asynccontextmanager
    async def lifespan(app):
        children=[]
        if os.getenv("NEXUS_MANAGE_CHILDREN","").lower()=="true":
            from .launch import start_internal_children
            children=start_internal_children(os.getenv("PORT","8000"))
        app.state.children=children
        if settings.database_url:
            await store.start()
        worker = asyncio.create_task(traces.worker())
        # Partition—not increase—the fixed connection budget. A request stays on
        # one client for embedding, retries, schema repair and streaming.
        app.state.clients=[httpx.AsyncClient(
            transport=transport_factory(i) if transport_factory is not None else transport,
            timeout=httpx.Timeout(settings.request_timeout,connect=8),
            limits=httpx.Limits(max_connections=128//shards,max_keepalive_connections=32//shards))
            for i in range(shards)]
        app.state.client_cycle=itertools.cycle(app.state.clients)
        app.state.client=app.state.clients[0]  # backwards-compatible test/admin handle
        mcp_ready=asyncio.Event()
        mcp_stop=asyncio.Event()
        async def mcp_lifecycle():
            async with mcp.session_manager.run():
                mcp_ready.set()
                await mcp_stop.wait()
        mcp_task=asyncio.create_task(mcp_lifecycle())
        try:
            await asyncio.wait_for(mcp_ready.wait(),timeout=5)
            if children:
                async with httpx.AsyncClient(timeout=2,trust_env=False) as health_client:
                    for _ in range(40):
                        if any(p.poll() is not None for p in children):
                            raise RuntimeError("Internal service failed to start")
                        try:
                            checks=await asyncio.gather(*(health_client.get(f"http://127.0.0.1:{port}/healthz") for port in (8001,8002)))
                            if all(r.status_code==200 for r in checks):
                                break
                        except httpx.HTTPError:
                            pass
                        await asyncio.sleep(.5)
                    else:
                        raise RuntimeError("Internal services did not become ready")
            yield
        finally:
            mcp_stop.set()
            await asyncio.gather(mcp_task,return_exceptions=True)
            if children:
                from .launch import stop_children
                await asyncio.to_thread(stop_children,children)
            await asyncio.gather(*(client.aclose() for client in app.state.clients))
            await traces.queue.join()
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
            if settings.database_url:
                await store.close()

    app = FastAPI(title="Tomato Nexus", version="0.1.0", lifespan=lifespan)
    app.state.store, app.state.router, app.state.traces = store, router, traces

    @app.exception_handler(GatewayError)
    async def gateway_error(_, exc):
        return error(exc.status, exc.code, exc.message)

    @app.get("/healthz")
    async def health():
        children=getattr(app.state,"children",[])
        if children and any(p.poll() is not None for p in children):
            return JSONResponse({"status":"degraded","components":"internal process unavailable"},status_code=503)
        return {"status": "ok", "providers": len(settings.providers), "storage": "postgres" if settings.database_url else "memory",
                "internal_components":len(children)}

    @app.get("/api/eval/providers")
    async def eval_providers():
        if not settings.enable_eval:
            raise GatewayError(404, "not_found", "Not found")
        return {"providers": [provider.name for provider in settings.providers]}

    @app.post("/api/eval/team")
    async def eval_team(request: Request):
        if not settings.enable_eval:
            raise GatewayError(404, "not_found", "Not found")
        body = await get_json(request)
        # Unauthenticated evaluator keys are limited to a short synthetic demo,
        # not arbitrary admin-sized allocations. Global caps still apply.
        rpm=body.get("rpm",5)
        tokens=body.get("token_budget",10_000)
        budget=body.get("budget_inr",1)
        try:
            nominal=Decimal(str(budget))
            if (type(rpm) is not int or not 1 <= rpm <= 10
                or type(tokens) is not int or not 1 <= tokens <= 12_000
                or not nominal.is_finite() or not 0 <= nominal <= 1):
                raise ValueError("Public evaluator: maximum INR 1, 12,000 tokens, 10 RPM; ask the owner for larger admin allocations")
        except (InvalidOperation, ValueError):
            raise GatewayError(400,"invalid_evaluator_limits","Public evaluator: maximum INR 1, 12,000 tokens, 10 RPM") from None
        try:
            team, api_key = await store.create_team(
                rpm=rpm, budget_inr=nominal,
                blocked_topics=body.get("blocked_topics", []),
                token_budget=tokens,
                policy=body.get("policy", "cheapest"))
        except ValueError as exc:
            raise GatewayError(400, "invalid_team", str(exc)) from None
        except LimitError as exc:
            raise GatewayError(429, exc.code, "Team limit reached") from None
        return {"api_key": api_key, "team_id": team.id}

    def require_admin(request):
        if not settings.admin_key or not hmac.compare_digest(bearer(request), settings.admin_key):
            raise GatewayError(401, "unauthorized", "Admin authentication required")

    @app.get("/api/admin/stats")
    async def admin_stats(request: Request):
        require_admin(request)
        stats = await traces.snapshot() if isinstance(traces,PostgresTracePipeline) else traces.stats()
        return stats | {"semantic_hit_rate": cache.hit_rate()}


    def public_team(team):
        value = asdict(team)
        value["budget_inr"] = value.pop("budget") / 1_000_000
        value["spent_inr"] = value.pop("spent") / 1_000_000
        return value

    @app.get("/api/admin/teams")
    async def admin_teams(request: Request):
        require_admin(request)
        return {"teams": [public_team(t) for t in await store.list_teams()]}

    @app.post("/api/admin/teams", status_code=201)
    async def admin_create_team(request: Request):
        require_admin(request)
        body=await get_json(request)
        allowed={"name","rpm","budget_inr","token_budget","policy","blocked_topics"}
        try:
            team,key=await store.create_team(**{k:v for k,v in body.items() if k in allowed})
        except ValueError as exc:
            raise GatewayError(400,"invalid_team",str(exc)) from None
        except LimitError as exc:
            raise GatewayError(429,exc.code,"Team limit reached") from None
        return {"team":public_team(team),"api_key":key}

    @app.patch("/api/admin/teams/{team_id}")
    async def admin_update_team(team_id:str,request:Request):
        require_admin(request)
        body=await get_json(request)
        try:
            team=await store.update_team(team_id,body)
        except ValueError as exc:
            raise GatewayError(400,"invalid_team",str(exc)) from None
        if team is None:
            raise GatewayError(404,"not_found","Team not found")
        return {"team":public_team(team)}

    @app.post("/api/admin/teams/{team_id}/rotate-key")
    async def rotate_key(team_id:str,request:Request):
        require_admin(request)
        key=await store.rotate_key(team_id)
        if not key:
            raise GatewayError(404,"not_found","Team not found")
        return {"team_id":team_id,"api_key":key}

    @app.get("/api/admin/traces")
    async def admin_traces(request:Request):
        require_admin(request)
        # Current process recent rows. Persistent aggregates are available through stats.
        return {"traces":[asdict(t) for t in list(traces.rows)[-100:][::-1]]}

    @app.post("/v1/chat/completions")
    async def completion(request: Request):
        start = time.perf_counter()
        key = bearer(request)
        team = await store.authenticate(key)
        if not team:
            raise GatewayError(401, "invalid_api_key", "Valid team API key required")
        outbound_client=next(app.state.client_cycle)
        trace = Trace(secrets.token_hex(12), team.id, team.policy)
        defer_trace = True
        reservation = None
        settled = False
        estimated_input = 0
        cap = 0
        provider = None
        first_provider = None
        repair_available = True
        body = None

        def add_usage(usage, p, ambiguous=False):
            if usage is None:
                usage = (estimated_input, cap)
                trace.usage_estimated = True
            if ambiguous:
                trace.usage_estimated = True
            trace.prompt_tokens += usage[0]
            trace.completion_tokens += usage[1]
            trace.cost_micro_inr += p.cost(*usage)

        async def finalize():
            nonlocal settled
            if settled:
                return
            settled = True
            trace.latency_ms = round((time.perf_counter() - start) * 1000, 2)
            if reservation:
                await store.settle(reservation, trace.prompt_tokens + trace.completion_tokens + trace.embedding_tokens, trace.cost_micro_inr)
            traces.emit(trace)

        try:
            body = await get_json(request)
            messages, stream, cap = validate_chat(body)
            if contains_blocked(messages, team.blocked):
                raise GatewayError(400, "blocked_topic", "Request blocked by team policy")
            # Redact all user-controlled textual content that is sent upstream, including tool arguments.
            original_body = body
            body = protect(body)
            chaos_requested = settings.enable_eval and bool(request.headers.get("X-Tomato-Chaos"))
            cache_query = context_key(team.id, body, original_body, team.policy) if embedder and not chaos_requested else None
            cache_vector = None
            validator = schema_validator(body.get("response_format"))
            if stream and validator:
                raise GatewayError(400, "unsupported_stream_schema", "Use non-streaming for strict schema validation")
            if not settings.providers:
                raise GatewayError(503, "providers_unavailable", "No real provider configured")
            ordered = await router.order(team.policy, body["model"])
            first_provider = ordered[0].name
            estimated_input = len(json.dumps(body, ensure_ascii=False).encode()) + 128 + 24 * len(messages)
            # Bound exposure across up to two attempts per configured provider plus a schema repair.
            cost_bound = 2 * sum(p.cost(estimated_input + 128, cap) for p in ordered)
            attempts_bound = 2 * len(ordered)
            if validator:
                cost_bound += max(p.cost(estimated_input + 128, cap) for p in ordered)
                attempts_bound += 1
            estimated_embed = len(cache_query.question.encode()) + 64 if cache_query else 0
            if cache_query:
                cost_bound += embedder.max_cost(estimated_embed)
            try:
                reservation = await store.reserve(key, team.id, attempts_bound * (estimated_input + 128 + cap) + estimated_embed, cost_bound)
            except LimitError as exc:
                raise GatewayError(401 if exc.code=="invalid_api_key" else 429, exc.code, "Team key revoked" if exc.code=="invalid_api_key" else "Team rate or budget limit exceeded") from None

            if cache_query:
                try:
                    cache_vector, embed_tokens = await embedder.embed(outbound_client, cache_query.question)
                    if embed_tokens is None:
                        embed_tokens = estimated_embed
                        trace.usage_estimated = True
                    trace.embedding_tokens += embed_tokens
                    trace.cost_micro_inr += embedder.max_cost(embed_tokens)
                    cached = await cache.lookup(cache_query, cache_vector)
                    if cached is not None:
                        trace.cache_hit = True
                        trace.provider = "semantic-cache"
                        trace.status = 200
                        cached["id"] = "cache_" + trace.id
                        cached["usage"] = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
                        return JSONResponse(cached, headers={"X-Nexus-Cache": "HIT",
                                                            "X-Nexus-Trace-ID": trace.id,
                                                            "X-Nexus-Cost-Micro-INR": str(trace.cost_micro_inr),
                                                            "X-Nexus-Usage-Estimated": str(trace.usage_estimated).lower()})
                except (httpx.HTTPError, ValueError, KeyError, TypeError):
                    # A transient embedding failure must not make the gateway unavailable.
                    cache_vector = None
                    trace.usage_estimated = True
                    if trace.embedding_tokens == 0:
                        trace.embedding_tokens = estimated_embed
                        trace.cost_micro_inr += embedder.max_cost(estimated_embed)
            chaos = request.headers.get("X-Tomato-Chaos", "") if settings.enable_eval else ""
            had_upstream_failure = False
            for provider in ordered:
                if chaos == f"fail-provider={provider.name}":
                    trace.attempts += 1
                    had_upstream_failure = True
                    continue
                attempts = 0
                while attempts < 2:
                    if not await router.acquire(provider.name):
                        had_upstream_failure = True
                        break
                    attempts += 1
                    trace.attempts += 1
                    upstream_begin = time.perf_counter()
                    response = None
                    outcome = "transient"
                    ambiguous = False
                    try:
                        payload = provider_payload(body, provider, stream, cap)
                        response = await open_response(outbound_client, provider, payload)
                        if response.status_code >= 400:
                            outcome = "transient" if transient(response.status_code) else "permanent"
                            # Do not leak provider error bodies or API credentials.
                            had_upstream_failure = True
                        elif stream:
                            iterator = events(response)
                            first = await anext(iterator, None)
                            if first is None or first == "[DONE]":
                                raise ValueError("empty upstream stream")
                            first_payload = json.loads(first)
                            if "error" in first_payload:
                                raise ValueError("upstream stream error")
                            trace.provider = provider.name
                            trace.fallback = had_upstream_failure or provider.name != first_provider
                            trace.status = 200

                            async def relay(response=response, first=first,
                                            iterator=iterator, p=provider, started=upstream_begin):
                                usage = None
                                finished = False
                                client_aborted = False
                                try:
                                    data = first
                                    while data is not None:
                                        if data == "[DONE]":
                                            yield "data: [DONE]\n\n"
                                            finished = True
                                            break
                                        decoded = json.loads(data)
                                        if "error" in decoded:
                                            raise ValueError("provider stream error")
                                        usage = extract_usage(decoded) or usage
                                        yield f"data: {data}\n\n"
                                        data = await anext(iterator, None)
                                    if not finished:
                                        trace.partial = True
                                        yield 'data: {"error":{"code":"upstream_stream_interrupted","message":"Stream interrupted"}}\n\n'
                                        yield "data: [DONE]\n\n"
                                except (asyncio.CancelledError, GeneratorExit):
                                    client_aborted = True
                                    trace.partial = True
                                    raise
                                except Exception:
                                    trace.partial = True
                                    yield 'data: {"error":{"code":"upstream_stream_interrupted","message":"Stream interrupted"}}\n\n'
                                    yield "data: [DONE]\n\n"
                                finally:
                                    # GeneratorExit (ASGI 2.4 send failure) is not CancelledError.
                                    # All unfinished exits must appear as partial, even if the client disappeared.
                                    if not finished:
                                        trace.partial = True
                                    async def finish_relay():
                                        try:
                                            await response.aclose()
                                        finally:
                                            try:
                                                await router.finish(p.name, "ok" if finished else "cancelled" if client_aborted else "transient",
                                                                    (time.perf_counter() - started) * 1000)
                                            finally:
                                                add_usage(usage, p)
                                                await finalize()
                                    # Cleanup and accounting must survive a cancelled outbound stream.
                                    await asyncio.shield(finish_relay())

                            defer_trace = False
                            response = None  # ownership transferred to relay
                            outcome = "delegated"
                            return StreamingResponse(relay(), media_type="text/event-stream",
                                                     headers={"Cache-Control": "no-cache",
                                                              "X-Accel-Buffering": "no",
                                                              "X-Nexus-Provider": provider.name,
                                                              "X-Nexus-Trace-ID": trace.id,
                                                              "X-Nexus-Fallback": str(trace.fallback).lower()})
                        else:
                            raw = await response.aread()
                            result = json.loads(raw)
                            if not isinstance(result, dict) or not isinstance(result.get("choices"), list) or not result["choices"]:
                                raise ValueError("invalid upstream completion")
                            add_usage(extract_usage(result), provider)
                            if not valid_schema_response(result, validator):
                                if repair_available:
                                    repair_available = False
                                    trace.attempts += 1
                                    # Repair without replaying the invalid output or leaking it into logs.
                                    repaired_body = dict(body, messages=body["messages"] + [
                                        {"role": "user", "content": "Return only JSON conforming exactly to the requested JSON schema."}])
                                    repair = await open_response(outbound_client, provider,
                                                               provider_payload(repaired_body, provider, False, cap))
                                    try:
                                        if repair.status_code < 400:
                                            result = json.loads(await repair.aread())
                                            add_usage(extract_usage(result), provider)
                                        else:
                                            raise ValueError("schema repair failed upstream")
                                    finally:
                                        await repair.aclose()
                                if not valid_schema_response(result, validator):
                                    raise GatewayError(422, "schema_validation_failed", "Output failed JSON schema validation")
                            trace.provider = provider.name
                            trace.fallback = had_upstream_failure or provider.name != first_provider
                            trace.status = 200
                            outcome = "ok"
                            if cache_query is not None and cache_vector is not None and not trace.fallback:
                                await cache.put(cache_query, cache_vector, result)
                            return JSONResponse(result, headers={"X-Nexus-Provider": provider.name,
                                                                 "X-Nexus-Trace-ID": trace.id,
                                                                 "X-Nexus-Fallback": str(trace.fallback).lower(),
                                                                 "X-Nexus-Cost-Micro-INR": str(trace.cost_micro_inr),
                                                                 "X-Nexus-Usage-Estimated": str(trace.usage_estimated).lower()})
                    except GatewayError:
                        outcome = "permanent"
                        raise
                    except asyncio.CancelledError:
                        outcome = "cancelled"
                        if response is not None:
                            add_usage(None, provider, ambiguous=True)
                        raise
                    except (httpx.HTTPError, ValueError, StopAsyncIteration):
                        outcome = "transient"
                        had_upstream_failure = True
                        # A timeout or malformed success response has no trustworthy usage record.
                        # Conservatively charge a bounded estimate and flag the trace for reconciliation.
                        ambiguous = True
                    finally:
                        if response is not None:
                            await response.aclose()
                        if ambiguous:
                            add_usage(None, provider, ambiguous=True)
                        if outcome != "delegated":
                            await router.finish(provider.name, outcome, (time.perf_counter() - upstream_begin) * 1000)
                    if outcome == "permanent":
                        break
                    if attempts < 2:
                        await asyncio.sleep(settings.retry_delay * (2 ** (attempts - 1)))
            raise GatewayError(503, "providers_unavailable", "All available providers failed or are unavailable")
        except GatewayError as exc:
            trace.status = exc.status
            raise
        except asyncio.CancelledError:
            trace.status = 499
            trace.partial = True
            raise
        except Exception:
            trace.status = 500
            raise GatewayError(500, "internal_error", "Request could not be completed") from None
        finally:
            if defer_trace:
                await asyncio.shield(finalize())

    if os.getenv("NEXUS_INTERNAL_SERVICES","").lower()=="true":
        @app.api_route("/control/api/admin/{subpath:path}", methods=["GET","POST"])
        async def control_proxy(subpath:str,request:Request):
            require_admin(request)
            # Forward only the documented control plane's fixed routes.
            prefixes={"prompts","datasets","evals"}
            if subpath.split("/")[0] not in prefixes or any(
                part in {"",".",".."} for part in subpath.split("/")
            ):
                raise GatewayError(404,"not_found","Not found")
            return await internal_proxy(request,"http://127.0.0.1:8001/api/admin/"+subpath,True)

        @app.post("/demo/refund/chat")
        async def refund_proxy(request:Request):
            require_admin(request)
            return await internal_proxy(request,"http://127.0.0.1:8002/api/refund/chat",False)

        async def internal_proxy(request,url,admin):
            payload=await get_json(request) if request.method!="GET" else None
            headers={"Authorization":"Bearer "+settings.admin_key} if admin else {}
            try:
                async with httpx.AsyncClient(timeout=60,trust_env=False) as internal_client:
                    response=await internal_client.request(request.method,url,headers=headers,json=payload)
                return JSONResponse(response.json(),status_code=response.status_code)
            except (httpx.HTTPError,ValueError):
                raise GatewayError(503,"component_unavailable","Internal service is unavailable") from None

    app.mount("/mcp",mcp_app,name="analytics-mcp")
    frontend = Path(__file__).resolve().parent.parent / "frontend"
    if frontend.is_dir():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="dashboard")
    return app

app = create_app(settings_from_env())
