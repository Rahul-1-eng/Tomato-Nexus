import unittest
import httpx
from nexus.control import create_control

class ControlTests(unittest.IsolatedAsyncioTestCase):
    async def test_prompt_promotion_and_two_by_two_background_eval(self):
        calls=[]
        async def upstream(req):
            import json
            body=json.loads(req.content)
            self.assertEqual(req.headers["authorization"],"Bearer eval-key")
            calls.append(body)
            return httpx.Response(200,json={"model":body["model"],"choices":[{"message":{"content":"expected answer"}}]},
                headers={"X-Nexus-Cost-Micro-INR":"1000","X-Nexus-Trace-ID":"fixture"})
        app=create_control("https://gateway.test","eval-key","admin",httpx.MockTransport(upstream))
        h={"Authorization":"Bearer admin"}
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://control") as c:
                for version,template in [(1,"Explain ${topic}"),(2,"Briefly explain ${topic}")]:
                    r=await c.post("/api/admin/prompts",headers=h,json={"name":"help","template":template})
                    self.assertEqual(r.json()["version"],version)
                await c.post("/api/admin/prompts/help/promote",headers=h,json={"version":2})
                r=await c.post("/api/admin/prompts/help/render",headers=h,json={"variables":{"topic":"trees"}})
                self.assertEqual(r.json(),{"version":2,"prompt":"Briefly explain trees"})
                await c.post("/api/admin/datasets",headers=h,json={"name":"fixture","cases":[{"variables":{"topic":"trees"},"expected":"expected"}]})
                r=await c.post("/api/admin/evals",headers=h,json={"prompt":"help","versions":[1,2],"models":["gemini","groq"],"dataset":"fixture"})
                self.assertEqual(r.status_code,202,r.text)
                await app.state.registry.queue.join()
                result=(await c.get("/api/admin/evals/"+r.json()["job_id"],headers=h)).json()
                self.assertEqual(result["status"],"complete")
                self.assertEqual(len(result["report"]),4)
                self.assertEqual(len(calls),4)
                self.assertTrue(all(row["accuracy"]==1 for row in result["report"]))
                self.assertEqual((await c.post("/api/admin/prompts",json={"name":"bad","template":"bad"})).status_code,401)
