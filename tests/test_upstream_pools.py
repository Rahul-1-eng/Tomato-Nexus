import json
import unittest
import httpx
from nexus.config import Provider,Settings
from nexus.gateway import create_app

class ShardTests(unittest.IsolatedAsyncioTestCase):
    async def test_pool_shards_hold_request_affinity_and_close(self):
        calls=[]
        closed=[]
        class Transport(httpx.MockTransport):
            def __init__(self,idx):
                self.idx=idx
                super().__init__(self.dispatch)
            async def dispatch(self,req):
                content=json.loads(req.content)["messages"][0]["content"]
                calls.append((self.idx,req.url.host,content))
                if content=="fallback" and req.url.host=="gemini.test":
                    return httpx.Response(429,json={"error":"temporary"})
                return httpx.Response(200,json={"choices":[{"message":{"content":"ok"}}],"usage":{"prompt_tokens":5,"completion_tokens":2}})
            async def aclose(self):
                closed.append(self.idx)
                await super().aclose()
        providers=(Provider("gemini","https://gemini.test","fixture","gemini",1,1,0,1),
                   Provider("groq","https://groq.test","fixture","groq",1,1,1,0))
        app=create_app(Settings(providers,True,"admin",retry_delay=0,upstream_pool_shards=4),
                       transport_factory=Transport)
        async with app.router.lifespan_context(app):
            _,key=await app.state.store.create_team(budget_inr=1,token_budget=100000,rpm=60)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as c:
                for text in ["fallback","b","c","d","e"]:
                    r=await c.post("/v1/chat/completions",headers={"Authorization":"Bearer "+key},
                                   json={"model":"gemini","messages":[{"role":"user","content":text}],"max_tokens":16})
                    self.assertEqual(r.status_code,200)
                self.assertEqual([call[0] for call in calls if call[2]=="fallback"],[0,0,0])
                self.assertEqual([call[1] for call in calls if call[2]=="fallback"],["gemini.test","gemini.test","groq.test"])
                self.assertEqual([call[0] for call in calls if call[2]!="fallback"],[1,2,3,0])
                self.assertEqual(len(app.state.clients),4)
        self.assertEqual(sorted(closed),[0,1,2,3])

    def test_invalid_pool_counts_and_shared_injected_transport_rejected(self):
        for n in [0,3,9,True]:
            with self.assertRaises(ValueError):
                create_app(Settings((),upstream_pool_shards=n))
        transport=httpx.MockTransport(lambda req:httpx.Response(500))
        with self.assertRaises(ValueError):
            create_app(Settings((),upstream_pool_shards=2),transport)
