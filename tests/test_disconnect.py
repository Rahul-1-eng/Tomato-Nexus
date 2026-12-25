"""ASGI client disconnect regression for both Starlette streaming paths."""
import asyncio
import json
import unittest
import httpx
from starlette.requests import ClientDisconnect
from nexus.config import Provider, Settings
from nexus.gateway import create_app

class BlockedStream(httpx.AsyncByteStream):
    def __init__(self):
        self.closed=False
    async def __aiter__(self):
        yield b'data: {"choices":[{"index":0,"delta":{"content":"hello"}}]}\n\n'
        await asyncio.sleep(60)
    async def aclose(self):
        self.closed=True

class DisconnectTests(unittest.IsolatedAsyncioTestCase):
    async def verify_disconnect(self, spec):
        stream=BlockedStream()
        calls=[]
        async def upstream(req):
            calls.append(req)
            return httpx.Response(200, stream=stream, headers={"Content-Type":"text/event-stream"})
        provider=Provider("fixture","https://fixture.invalid","fixture","model",1_000_000,1_000_000,0,0)
        app=create_app(Settings((provider,),True,"admin"),httpx.MockTransport(upstream))
        async with app.router.lifespan_context(app):
            _,key=await app.state.store.create_team(budget_inr=1,token_budget=10000,rpm=5)
            body=json.dumps({"model":"auto","stream":True,"max_tokens":16,
                "messages":[{"role":"user","content":"synthetic fixture"}]}).encode()
            disconnect=asyncio.Event()
            first=True
            async def receive():
                nonlocal first
                if first:
                    first=False
                    return {"type":"http.request","body":body,"more_body":False}
                await disconnect.wait()
                return {"type":"http.disconnect"}
            async def send(message):
                if message["type"]=="http.response.body" and message.get("body"):
                    if spec=="2.4":
                        raise OSError("fixture client disconnected")
                    disconnect.set()
            scope={"type":"http","asgi":{"version":"3.0","spec_version":spec},"http_version":"1.1",
                    "method":"POST","scheme":"http","path":"/v1/chat/completions",
                    "raw_path":b"/v1/chat/completions","query_string":b"","root_path":"",
                    "headers":[(b"authorization",("Bearer "+key).encode()),(b"content-type",b"application/json")],
                    "client":("127.0.0.1",1),"server":("test",80)}
            try:
                await asyncio.wait_for(app(scope,receive,send),3)
            except ClientDisconnect:
                self.assertEqual(spec,"2.4")
            # Generator finalization and shielded accounting can be scheduled separately.
            for _ in range(100):
                if app.state.traces.rows:
                    break
                await asyncio.sleep(.01)
            await asyncio.wait_for(app.state.traces.queue.join(),2)
            team=await app.state.store.authenticate(key)
            self.assertEqual(len(calls),1)
            self.assertTrue(stream.closed)
            self.assertEqual((team.reserved,team.reserved_tokens),(0,0))
            self.assertEqual(len(app.state.traces.rows),1)
            trace=app.state.traces.rows[-1]
            self.assertTrue(trace.partial)
            self.assertTrue(trace.usage_estimated)
            self.assertFalse(trace.fallback)
            self.assertEqual(app.state.router.circuits["fixture"].failures,0)
            self.assertEqual(app.state.router.circuits["fixture"].opened_at,0)
            self.assertEqual(team.tokens,trace.prompt_tokens+trace.completion_tokens)
            self.assertEqual(team.spent,trace.cost_micro_inr)

    async def test_asgi_23_receive_disconnect(self):
        await self.verify_disconnect("2.3")

    async def test_asgi_24_send_disconnect(self):
        await self.verify_disconnect("2.4")
