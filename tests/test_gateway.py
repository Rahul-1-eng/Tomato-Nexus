import asyncio
import json
import unittest

import httpx

from nexus.config import Provider, Settings
from nexus.gateway import create_app
from nexus.guards import redact
from nexus.store import LimitError, MemoryStore

GEMINI = Provider("gemini", "https://gemini.test", "upstream-secret-a", "gemini-test",
                  10_000_000, 10_000_000, 0, 1)
GROQ = Provider("groq", "https://groq.test", "upstream-secret-b", "groq-test",
                20_000_000, 20_000_000, 1, 0)


def completion(text="ok", tool=False):
    message = {"role": "assistant", "content": text}
    if tool:
        message["tool_calls"] = [{"id": "call_1", "type": "function",
                                  "function": {"name": "lookup_order", "arguments": '{"id":"T1"}'}}]
    return {"id": "c1", "object": "chat.completion", "choices": [
        {"index": 0, "message": message, "finish_reason": "tool_calls" if tool else "stop"}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17}}


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.fail_gemini = False
        self.outputs = []
        self.stream_override = None
        async def upstream(request):
            provider = request.url.host.split(".")[0]
            body = json.loads(request.content)
            self.calls.append((provider, body, request.headers.get("authorization")))
            if provider == "gemini" and self.fail_gemini:
                return httpx.Response(429, json={"error": "limited"})
            if body.get("stream"):
                text = ('data: {"choices":[{"index":0,"delta":{"role":"assistant"}}]}\n\n'
                        'data: {"choices":[{"index":0,"delta":{"content":"hello"}}]}\n\n'
                        'data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":5}}\n\n'
                        'data: [DONE]\n\n')
                return httpx.Response(200, text=self.stream_override if self.stream_override is not None else text, headers={"Content-Type": "text/event-stream"})
            return httpx.Response(200, json=completion(
                self.outputs.pop(0) if self.outputs else "ok", bool(body.get("tools"))))
        self.app = create_app(Settings((GEMINI, GROQ), True, "admin", retry_delay=0),
                              httpx.MockTransport(upstream))
        self.life = self.app.router.lifespan_context(self.app)
        await self.life.__aenter__()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test")

    async def asyncTearDown(self):
        await self.client.aclose()
        await self.life.__aexit__(None, None, None)

    async def team(self, **kwargs):
        r = await self.client.post("/api/eval/team", json=kwargs)
        self.assertEqual(r.status_code, 200, r.text)
        return {"Authorization": "Bearer " + r.json()["api_key"]}

    async def call(self, headers, **kwargs):
        data = {"model": "auto", "messages": [{"role":"user", "content":"test prompt"}]}
        data.update(kwargs)
        return await self.client.post("/v1/chat/completions", headers=headers, json=data)

    async def test_public_evaluator_allocations_are_bounded(self):
        for payload in ({"budget_inr":2},{"token_budget":12001},{"rpm":11},{"rpm":True},
                        {"budget_inr":"NaN"},{"token_budget":False},{"budget_inr":-1}):
            response=await self.client.post("/api/eval/team",json=payload)
            self.assertEqual(response.status_code,400)
            self.assertEqual(response.json()["error"]["code"],"invalid_evaluator_limits")
        self.assertEqual(len(await self.app.state.store.list_teams()),0)
        default=await self.team()
        key=default["Authorization"].removeprefix("Bearer ")
        team=await self.app.state.store.authenticate(key)
        self.assertEqual((team.budget,team.token_budget,team.rpm),(1_000_000,10_000,5))
        response=await self.client.post("/api/admin/teams",headers={"Authorization":"Bearer admin"},
                  json={"budget_inr":20,"token_budget":100_000,"rpm":100})
        self.assertEqual(response.status_code,201)
        self.assertEqual(response.json()["team"]["rpm"],100)
        self.assertEqual(len(self.calls),0)

    async def test_unknown_model_routing_and_chaos(self):
        h = await self.team()
        self.assertEqual((await self.client.get("/api/eval/providers")).json(), {"providers":["gemini", "groq"]})
        r = await self.call(h | {"X-Tomato-Chaos": "fail-provider=gemini"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.headers["X-Nexus-Provider"], "groq")
        self.assertEqual(r.headers["X-Nexus-Fallback"], "true")
        self.assertEqual([x[0] for x in self.calls], ["groq"])
        self.assertEqual(self.calls[0][1]["model"], "groq-test")

    async def test_retry_then_fallback(self):
        self.fail_gemini = True
        r = await self.call(await self.team())
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([x[0] for x in self.calls], ["gemini", "gemini", "groq"])

    async def test_policy_and_tools(self):
        h = await self.team(policy="fastest")
        r = await self.call(h, tools=[{"type":"function","function":{"name":"lookup_order","parameters":{"type":"object"}}}])
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.headers["X-Nexus-Provider"], "groq")
        self.assertEqual(r.json()["choices"][0]["message"]["tool_calls"][0]["function"]["name"], "lookup_order")

    async def test_streaming_and_exact_usage(self):
        h = await self.team()
        r = await self.call(h, stream=True)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn("text/event-stream", r.headers["Content-Type"])
        self.assertIn("data: [DONE]", r.text)
        self.assertIn("hello", r.text)
        await self.app.state.traces.queue.join()
        t = self.app.state.traces.rows[-1]
        self.assertEqual((t.prompt_tokens, t.completion_tokens), (12, 5))
        self.assertFalse(t.usage_estimated)
        self.assertEqual(t.cost_micro_inr, GEMINI.cost(12, 5))

    async def assert_interrupted_stream(self, tail, usage_known):
        self.stream_override = ('data: {"choices":[{"index":0,"delta":{"content":"partial"}}]}\n\n' + tail)
        h = await self.team()
        r = await self.call(h, stream=True, max_tokens=16)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["X-Nexus-Provider"], "gemini")
        self.assertEqual(r.text.count('"content":"partial"'), 1)
        self.assertEqual(r.text.count("data: [DONE]"), 1)
        self.assertIn("upstream_stream_interrupted", r.text)
        self.assertNotIn("private upstream detail", r.text)
        # Output has already started: a retry/fallback would splice or duplicate an answer.
        self.assertEqual([call[0] for call in self.calls], ["gemini"])
        await asyncio.wait_for(self.app.state.traces.queue.join(), 2)
        self.assertEqual(len(self.app.state.traces.rows), 1)
        trace = self.app.state.traces.rows[-1]
        self.assertTrue(trace.partial)
        self.assertFalse(trace.fallback)
        self.assertEqual(trace.usage_estimated, not usage_known)
        if usage_known:
            self.assertEqual((trace.prompt_tokens, trace.completion_tokens), (12, 5))
        else:
            self.assertGreater(trace.prompt_tokens, 0)
            self.assertEqual(trace.completion_tokens, 16)
        team = await self.app.state.store.authenticate(h["Authorization"].removeprefix("Bearer "))
        self.assertEqual((team.reserved, team.reserved_tokens), (0, 0))
        self.assertEqual(team.tokens, trace.prompt_tokens + trace.completion_tokens)
        self.assertEqual(team.spent, trace.cost_micro_inr)
        self.assertEqual(self.app.state.traces.stats()["error_rate"], 1)

    async def test_stream_eof_before_done_is_partial_and_settles_estimate(self):
        await self.assert_interrupted_stream("", False)

    async def test_stream_error_after_usage_preserves_usage_no_replay(self):
        await self.assert_interrupted_stream(
            'data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":5}}\n\n'
            'data: {"error":{"message":"private upstream detail"}}\n\n', True)

    async def test_redaction_before_provider_and_trace(self):
        h = await self.team()
        secret = "rahul@example.com +91 98765 43210 2345 6789 0123 ABCDE1234F"
        r = await self.call(h, messages=[{"role":"user","content":secret}])
        self.assertEqual(r.status_code, 200, r.text)
        sent = self.calls[-1][1]["messages"][0]["content"]
        self.assertEqual(sent, "[EMAIL] [PHONE] [AADHAAR] [PAN]")
        self.assertEqual(redact("फोन ९८७६५ ४३२१०"), "फोन [PHONE]")
        await self.app.state.traces.queue.join()
        self.assertNotIn(secret, str(self.app.state.traces.rows))

    async def test_blocked_rate_and_budget(self):
        h = await self.team(blocked_topics=["gambling"])
        self.assertEqual((await self.call(h, messages=[{"role":"user","content":"GAMBLING"}])).status_code,400)
        self.assertEqual(len(self.calls), 0)
        h = await self.team(rpm=1)
        self.assertEqual((await self.call(h)).status_code,200)
        self.assertEqual((await self.call(h)).status_code,429)
        h = await self.team(budget_inr=0)
        r = await self.call(h)
        self.assertEqual(r.status_code,429)
        self.assertEqual(r.json()["error"]["code"], "budget_exceeded")
        self.assertEqual((await self.call({"Authorization":"Bearer fake"})).status_code,401)

    async def test_schema_repaired_once(self):
        self.outputs = ["not json", '{"answer":"valid"}']
        fmt={"type":"json_schema","json_schema":{"name":"answer","schema":{"type":"object","properties":{"answer":{"type":"string"}},"required":["answer"]}}}
        r=await self.call(await self.team(),response_format=fmt)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(len(self.calls),2)
        self.assertEqual(json.loads(r.json()["choices"][0]["message"]["content"]),{"answer":"valid"})

    async def test_malformed_inputs_fail_before_upstream(self):
        h = await self.team()
        for kwargs in (
            {"messages":[{"role":[], "content":"x"}]},
            {"messages":[{"role":"user", "content":{"text":"bad"}}]},
            {"messages":[{"role":"user", "content":None}]},
            {"response_format":{"type":"json_schema", "json_schema":"bad"}},
            {"response_format":{"type":"json_schema", "json_schema":{"schema":{"$dynamicRef":"https://example.invalid/schema"}}}},
            {"response_format":{"type":"json_schema", "json_schema":{"schema":{"$ref":"https://example.invalid/schema"}}}},
        ):
            with self.subTest(kwargs=kwargs):
                r = await self.call(h, **kwargs)
                self.assertEqual(r.status_code,400,r.text)
        r = await self.client.post("/v1/chat/completions",headers=h,content='{"model":"auto","temperature":NaN,"messages":[{"role":"user","content":"test"}]}')
        self.assertEqual(r.status_code,400,r.text)
        nested = "x"
        for _ in range(40):
            nested = [nested]
        self.assertEqual((await self.call(h, extra=nested)).status_code,400)
        self.assertEqual(self.calls, [])

    async def test_eval_disabled(self):
        other = create_app(Settings((),False), httpx.MockTransport(lambda req: httpx.Response(500)))
        async with other.router.lifespan_context(other):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=other),base_url="http://test") as client:
                self.assertEqual((await client.get("/api/eval/providers")).status_code,404)
                self.assertEqual((await client.post("/api/eval/team",json={})).status_code,404)


class AtomicBudgetTests(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_reservations_cannot_overspend(self):
        s = MemoryStore()
        t,k = await s.create_team(budget_inr=1, token_budget=100)
        async def reserve():
            try: return await s.reserve(k,t.id,30,400_000)
            except LimitError: return None
        accepted = [r for r in await asyncio.gather(*(reserve() for _ in range(50))) if r]
        self.assertEqual(len(accepted),2)
        for r in accepted:
            await s.settle(r, 10, 100_000)
            await s.settle(r, 10, 100_000)  # repeated settlement is idempotent
        actual = await s.authenticate(k)
        self.assertEqual(actual.spent,200_000)
        self.assertEqual(actual.reserved,0)
        self.assertEqual(actual.tokens,20)

if __name__ == "__main__":
    unittest.main()

class IntegratedCacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_admin_and_semantic_cache_end_to_end(self):
        upstream_calls=[]
        class FixtureEmbedder:
            def max_cost(self, tokens): return tokens
            async def embed(self, client, text): return (1., 0.), 3
        async def upstream(request):
            upstream_calls.append(request)
            return httpx.Response(200,json=completion("Binary search halves the range."))
        app=create_app(Settings((GEMINI,GROQ),True,"admin",retry_delay=0),
                       httpx.MockTransport(upstream),FixtureEmbedder())
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as c:
                h={"Authorization":"Bearer admin"}
                self.assertEqual((await c.get("/api/admin/teams")).status_code,401)
                r=await c.post("/api/admin/teams",headers=h,json={"name":"Research","budget_inr":10})
                self.assertEqual(r.status_code,201,r.text)
                tid=r.json()["team"]["id"]
                team_key={"Authorization":"Bearer "+r.json()["api_key"]}
                update=await c.patch("/api/admin/teams/"+tid,headers=h,json={"rpm":5,"policy":"fastest"})
                self.assertEqual(update.json()["team"]["rpm"],5)
                body={"model":"auto","temperature":0,"messages":[{"role":"user","content":"Explain binary search using an example"}]}
                self.assertEqual((await c.post("/v1/chat/completions",headers=team_key,json=body)).status_code,200)
                body["messages"][0]["content"]="Explain binary search with an example"
                hit=await c.post("/v1/chat/completions",headers=team_key,json=body)
                self.assertEqual(hit.headers.get("X-Nexus-Cache"),"HIT")
                self.assertEqual(hit.json()["usage"]["total_tokens"],0)
                self.assertEqual(len(upstream_calls),1)
                await app.state.traces.queue.join()
                stats=(await c.get("/api/admin/stats",headers=h)).json()
                self.assertEqual(stats["cache_hits"],1)
                self.assertEqual(stats["semantic_hit_rate"],.5)
                listed=(await c.get("/api/admin/teams",headers=h)).json()
                self.assertNotIn("api_key",str(listed))

    async def test_fallback_does_not_poison_primary_cache(self):
        calls = []
        class FixtureEmbedder:
            def max_cost(self, tokens): return tokens
            async def embed(self, client, text): return (1., 0.), 3
        fail = True
        async def upstream(request):
            provider = request.url.host.split(".")[0]
            calls.append(provider)
            if provider == "gemini" and fail:
                return httpx.Response(429)
            return httpx.Response(200,json=completion(provider))
        app = create_app(Settings((GEMINI,GROQ),True,"admin",retry_delay=0),httpx.MockTransport(upstream),FixtureEmbedder())
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as c:
                r=await c.post("/api/eval/team",json={})
                h={"Authorization":"Bearer "+r.json()["api_key"]}
                body={"model":"auto","temperature":0,"messages":[{"role":"user","content":"Explain binary search using an example"}]}
                first=await c.post("/v1/chat/completions",headers=h,json=body)
                self.assertEqual(first.headers["X-Nexus-Fallback"],"true")
                self.assertEqual(first.headers["X-Nexus-Provider"],"groq")
                fail=False
                # A successful primary response must replace the fallback path.
                self.assertEqual(len(calls),3)
                second=await c.post("/v1/chat/completions",headers=h,json=body)
                self.assertNotEqual(second.headers.get("X-Nexus-Cache"),"HIT")
                self.assertEqual(second.headers["X-Nexus-Provider"],"gemini")
                third=await c.post("/v1/chat/completions",headers=h,json=body)
                self.assertEqual(third.headers["X-Nexus-Cache"],"HIT")

class KeyRotationTests(unittest.IsolatedAsyncioTestCase):
    async def test_rotating_team_key_preserves_budget_and_revokes_old_key(self):
        store=MemoryStore()
        team,key=await store.create_team(budget_inr=5)
        reservation=await store.reserve(key,team.id,20,100)
        new=await store.rotate_key(team.id)
        self.assertIsNone(await store.authenticate(key))
        self.assertIsNotNone(await store.authenticate(new))
        with self.assertRaises(LimitError):
            await store.reserve(key,team.id,20,100)
        await store.settle(reservation,10,50)
        state=await store.authenticate(new)
        self.assertEqual((state.spent,state.tokens,state.reserved),(50,10,0))
