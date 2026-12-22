"""Refund reference app: only synthetic orders, no real payment integration."""
import asyncio
import json
import os
import secrets
from dataclasses import dataclass
from contextlib import asynccontextmanager
from fastapi import FastAPI
from pydantic import BaseModel, Field
import httpx

TOOLS = [
    {"type":"function","function":{"name":"lookup_order","description":"Check the current customer's mock order",
      "parameters":{"type":"object","properties":{"order_id":{"type":"string"}},"required":["order_id"],"additionalProperties":False}}},
    {"type":"function","function":{"name":"issue_mock_refund","description":"Refund an eligible mock order after explicit user confirmation",
      "parameters":{"type":"object","properties":{"order_id":{"type":"string"}},"required":["order_id"],"additionalProperties":False}}}
]

@dataclass
class Order:
    id: str
    owner: str
    amount: int
    delivered: bool
    eligible: bool
    refunded: bool = False

class Orders:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.orders = {"T100":Order("T100","demo-customer",249,False,True),
                       "T101":Order("T101","demo-customer",499,True,False),
                       "T999":Order("T999","another-customer",800,False,True)}

    async def execute(self, tool, order_id, owner, confirmed_order):
        async with self.lock:
            order = self.orders.get(order_id)
            if not order or order.owner != owner:
                return {"error":"order_not_found"}
            if tool == "lookup_order":
                return {"order_id":order.id,"amount_inr":order.amount,"eligible":order.eligible,
                        "delivered":order.delivered,"refunded":order.refunded}
            if tool == "issue_mock_refund":
                # No LLM instruction or generated argument can authorize a payment.
                if confirmed_order != order.id:
                    return {"error":"explicit_confirmation_required"}
                if not order.eligible:
                    return {"error":"not_eligible"}
                already = order.refunded
                order.refunded = True
                return {"status":"already_refunded" if already else "mock_refunded",
                        "order_id":order.id,"amount_inr":order.amount,"synthetic":True}
            return {"error":"unknown_tool"}

class RefundRequest(BaseModel):
    message: str = Field(min_length=1,max_length=1000)
    confirmed_order_id: str | None = Field(default=None,max_length=30)

def create_agent(gateway_url=None, gateway_key=None, transport=None):
    database=Orders()
    gateway_url=(gateway_url or os.getenv("GATEWAY_URL","http://127.0.0.1:8000")).rstrip("/")
    gateway_key=gateway_key or os.getenv("REFUND_TEAM_KEY","")

    @asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(transport=transport,timeout=60) as client:
            app.state.client=client
            yield
    app=FastAPI(title="Tomato Nexus · Mock Refund Agent",lifespan=lifespan)
    app.state.orders=database

    @app.get("/healthz")
    async def health():
        return {"status":"ok","synthetic":True,"gateway_configured":bool(gateway_key)}

    @app.post("/api/refund/chat")
    async def refund(request:RefundRequest):
        if not gateway_key:
            return {"error":"gateway_not_configured","synthetic":True}
        messages=[{"role":"system","content":"You are a refund assistant for synthetic demo orders only. Use tools to verify order eligibility. Never claim a refund unless the tool returned success."},
                  {"role":"user","content":request.message}]
        trace_ids=[]
        calls=[]
        for _ in range(4):
            try:
                r=await app.state.client.post(gateway_url+"/v1/chat/completions",
                    headers={"Authorization":"Bearer "+gateway_key},
                    json={"model":"auto","messages":messages,"tools":TOOLS,"max_tokens":256})
                r.raise_for_status()
                response=r.json()
                msg=response["choices"][0]["message"]
            except (httpx.HTTPError,ValueError,KeyError,IndexError,TypeError):
                return {"error":"gateway_unavailable","trace_ids":trace_ids,"synthetic":True}
            if r.headers.get("X-Nexus-Trace-ID"):
                trace_ids.append(r.headers["X-Nexus-Trace-ID"])
            tool_calls=msg.get("tool_calls") or []
            if not tool_calls:
                return {"answer":msg.get("content") or "", "tools":calls,"trace_ids":trace_ids,"synthetic":True}
            messages.append({"role":"assistant","content":msg.get("content"),"tool_calls":tool_calls})
            for call in tool_calls[:4]:
                try:
                    name=call["function"]["name"]
                    args=json.loads(call["function"]["arguments"])
                    order_id=args["order_id"]
                    if not isinstance(order_id,str) or len(order_id)>30:
                        raise ValueError
                    result=await database.execute(name,order_id,"demo-customer",request.confirmed_order_id)
                except (KeyError,ValueError,TypeError):
                    result={"error":"invalid_tool_arguments"}
                    name="invalid"
                calls.append({"tool":name,"result":result})
                messages.append({"role":"tool","tool_call_id":call.get("id",secrets.token_hex(4)),
                                 "content":json.dumps(result)})
        return {"error":"tool_iteration_limit","tools":calls,"trace_ids":trace_ids,"synthetic":True}
    return app

app=create_agent()
