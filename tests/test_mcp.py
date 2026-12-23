import unittest
import httpx
from nexus.config import Settings
from nexus.gateway import create_app

class MCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_read_only_mcp_tools_require_admin(self):
        app=create_app(Settings((),admin_key="admin"),httpx.MockTransport(lambda request: httpx.Response(503)))
        headers={"Authorization":"Bearer admin","Accept":"application/json, text/event-stream",
                 "Content-Type":"application/json"}
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as c:
                address="/mcp/"
                request={"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"nexus-test","version":"1"}}}
                self.assertEqual((await c.post(address,json=request)).status_code,401)
                r=await c.post(address,json=request,headers=headers)
                self.assertEqual(r.status_code,200,r.text)
                protocol=r.json()["result"]["protocolVersion"]
                headers["MCP-Protocol-Version"]=protocol
                r=await c.post(address,json={"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}},headers=headers)
                self.assertEqual(r.status_code,200,r.text)
                self.assertEqual({t["name"] for t in r.json()["result"]["tools"]},{"top_spender_yesterday","gateway_metrics","team_budgets"})
                r=await c.post(address,json={"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"gateway_metrics","arguments":{}}},headers=headers)
                self.assertEqual(r.status_code,200,r.text)
                self.assertFalse(r.json()["result"].get("isError",False))
