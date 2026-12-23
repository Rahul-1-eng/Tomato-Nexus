"""Read-only MCP analytics tools on the actual gateway trace store."""
from datetime import datetime, timedelta, time, timezone
from zoneinfo import ZoneInfo

async def yesterday_spend(store):
    if not getattr(store,"pool",None):
        return {"status":"unavailable","reason":"Persistent trace database is required"}
    local=datetime.now(ZoneInfo("Asia/Kolkata")).date()
    start=datetime.combine(local-timedelta(days=1),time.min,ZoneInfo("Asia/Kolkata"))
    end=datetime.combine(local,time.min,ZoneInfo("Asia/Kolkata"))
    async with store.pool.acquire() as conn:
        rows=await conn.fetch("""SELECT t.team_id, coalesce(tm.name,t.team_id) AS name,
                sum((t.payload->>'cost_micro_inr')::bigint) AS total
                FROM nexus_traces t LEFT JOIN nexus_teams tm ON tm.id=t.team_id
                WHERE t.created_at >= $1 AND t.created_at < $2
                GROUP BY t.team_id,tm.name ORDER BY total DESC,t.team_id LIMIT 10""",start,end)
    teams=[{"team_id":r["team_id"],"name":r["name"],"nominal_spend_inr":int(r["total"] or 0)/1_000_000} for r in rows]
    return {"date":str(start.date()),"time_zone":"Asia/Kolkata","top_team":teams[0] if teams else None,"teams":teams}

def create_mcp(store,traces,settings):
    import hmac
    from mcp.server.fastmcp import FastMCP
    from mcp.server.transport_security import TransportSecuritySettings
    from starlette.responses import JSONResponse
    from starlette.datastructures import Headers
    mcp=FastMCP("Tomato Nexus Analytics",stateless_http=True,json_response=True,
                streamable_http_path="/",max_request_body_size=65536,
                transport_security=TransportSecuritySettings(
                    allowed_hosts=["localhost:*","127.0.0.1:*","test","tomato-nexus-gateway.onrender.com"],
                    allowed_origins=["http://localhost:*","http://127.0.0.1:*","https://tomato-nexus-gateway.onrender.com"]))
    @mcp.tool()
    async def top_spender_yesterday() -> dict:
        """Which team spent the most yesterday (IST)? Uses nominal INR trace accounting."""
        return await yesterday_spend(store)

    @mcp.tool()
    async def gateway_metrics() -> dict:
        """Read request count, p50/p95 latency, error rate, cache hits and team spend."""
        return await traces.snapshot() if hasattr(traces,"snapshot") else traces.stats()

    @mcp.tool()
    async def team_budgets() -> list[dict]:
        """List each team and budget, spend and token totals. Does not expose API keys."""
        return [{"team_id":t.id,"name":t.name,"budget_inr":t.budget/1e6,
                 "spent_inr":t.spent/1e6,"tokens":t.tokens,"token_budget":t.token_budget} for t in await store.list_teams()]

    inner=mcp.streamable_http_app()
    async def secured(scope,receive,send):
        if scope["type"]=="http":
            supplied=Headers(scope=scope).get("authorization","")
            if not settings.admin_key or not hmac.compare_digest(supplied,"Bearer "+settings.admin_key):
                await JSONResponse({"error":"admin authentication required"},status_code=401)(scope,receive,send)
                return
        await inner(scope,receive,send)
    return mcp,secured
