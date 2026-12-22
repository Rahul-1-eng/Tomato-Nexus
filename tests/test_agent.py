import unittest
import httpx
from nexus.agent import Orders, create_agent

class OrderTests(unittest.IsolatedAsyncioTestCase):
    async def test_agent_must_not_authorize_its_own_refund(self):
        orders=Orders()
        self.assertEqual((await orders.execute("issue_mock_refund","T100","demo-customer",None))["error"],
                         "explicit_confirmation_required")
        self.assertEqual((await orders.execute("lookup_order","T999","demo-customer",None))["error"],"order_not_found")
        self.assertEqual((await orders.execute("issue_mock_refund","T101","demo-customer","T101"))["error"],"not_eligible")
        first=await orders.execute("issue_mock_refund","T100","demo-customer","T100")
        again=await orders.execute("issue_mock_refund","T100","demo-customer","T100")
        self.assertEqual(first["status"],"mock_refunded")
        self.assertEqual(again["status"],"already_refunded")

    async def test_reference_agent_uses_only_gateway(self):
        seen=[]
        async def upstream(req):
            seen.append(str(req.url))
            self.assertEqual(req.headers["authorization"],"Bearer team-test")
            if len(seen)==1:
                m={"role":"assistant","content":None,"tool_calls":[{"id":"c1","type":"function","function":{"name":"lookup_order","arguments":'{"order_id":"T100"}'}}]}
            else:
                m={"role":"assistant","content":"This mock order is eligible."}
            return httpx.Response(200,json={"choices":[{"message":m}]},headers={"X-Nexus-Trace-ID":f"trace-{len(seen)}"})
        app=create_agent("https://gateway.test","team-test",httpx.MockTransport(upstream))
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://agent") as c:
                r=await c.post("/api/refund/chat",json={"message":"Check T100"})
                self.assertEqual(r.status_code,200,r.text)
                self.assertEqual(r.json()["trace_ids"],["trace-1","trace-2"])
                self.assertTrue(r.json()["tools"][0]["result"]["eligible"])
        self.assertEqual(seen,["https://gateway.test/v1/chat/completions"]*2)
