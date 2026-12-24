"""Bounded release recheck: one synthetic team, two small real model requests.

No API credentials are recorded. Set --run only when authorized to use the
configured providers. The protected MCP endpoint is checked without revealing
an admin key; an authenticated protocol check is a separate operator task.
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from scripts.live_smoke import request

def run(url):
    checks=[]
    def record(name, passed, **details):
        row={"test":name,"pass":bool(passed),**details}
        checks.append(row)
        print(json.dumps(row),flush=True)
    status,body,_=request(url,"/healthz")
    data=json.loads(body)
    record("health",status==200 and data.get("status")=="ok" and data.get("providers")==2,status=status,health=data)
    status,body,_=request(url,"/api/eval/providers")
    record("provider list",status==200 and set(json.loads(body).get("providers",[]))=={"gemini","groq"},status=status)
    status,_,_=request(url,"/")
    record("dashboard",status==200,status=status)
    initialize={"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"release-check","version":"1"}}}
    status,_,_=request(url,"/mcp/",initialize,headers={"Accept":"application/json, text/event-stream"})
    record("MCP admin authentication",status==401,status=status)
    status,body,_=request(url,"/api/eval/team",{"rpm":10,"budget_inr":1,"token_budget":12000})
    record("temporary bounded team",status==200,status=status)
    if status!=200:
        return checks
    key=json.loads(body)["api_key"]
    def chat(payload):
        return request(url,"/v1/chat/completions",payload,key)
    base={"model":"gemini","temperature":0.1,"max_tokens":128,"messages":[{"role":"user","content":"Return the number 12 in the requested JSON object."}]}
    malformed=base|{"messages":[{"role":[],"content":"malformed"}]}
    status,body,_=chat(malformed)
    record("malformed role rejected",status==400 and json.loads(body).get("error",{}).get("code")=="invalid_message",status=status)
    invalid=base|{"response_format":{"type":"json_schema","json_schema":{"schema":{"$dynamicRef":"https://example.invalid/schema"}}}}
    status,body,_=chat(invalid)
    record("external schema reference rejected",status==400 and json.loads(body).get("error",{}).get("code")=="invalid_schema",status=status)
    schema={"type":"json_schema","json_schema":{"name":"answer","strict":True,"schema":{"type":"object","properties":{"answer":{"type":"integer"}},"required":["answer"],"additionalProperties":False}}}
    status,body,headers=chat(base|{"response_format":schema})
    valid=False
    if status==200:
        try: valid=json.loads(json.loads(body)["choices"][0]["message"]["content"])=={"answer":12}
        except (ValueError, KeyError, TypeError, IndexError): pass
    record("live Gemini schema",status==200 and valid and headers.get("x-nexus-provider")=="gemini",status=status,provider=headers.get("x-nexus-provider"),fallback=headers.get("x-nexus-fallback"),cost_micro_inr=headers.get("x-nexus-cost-micro-inr"))
    status,body,headers=chat({"model":"groq","temperature":0.1,"max_tokens":128,"messages":[{"role":"user","content":"Reply only with 12."}]})
    valid=False
    if status==200:
        try: valid="12" in (json.loads(body)["choices"][0]["message"].get("content") or "")
        except (ValueError, KeyError,TypeError,IndexError): pass
    record("live Groq completion",status==200 and valid and headers.get("x-nexus-provider")=="groq",status=status,provider=headers.get("x-nexus-provider"),fallback=headers.get("x-nexus-fallback"),cost_micro_inr=headers.get("x-nexus-cost-micro-inr"))
    return checks

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--url",required=True)
    parser.add_argument("--run",action="store_true")
    parser.add_argument("--output",type=Path,default=Path("docs/live-dec23.json"))
    args=parser.parse_args()
    if not args.run: parser.error("Use --run for the bounded release checks")
    checks=run(args.url)
    report={"timestamp_utc":datetime.now(timezone.utc).isoformat(),"live_url":args.url,"checks":checks,"passed":sum(x["pass"] for x in checks),"total":len(checks)}
    args.output.write_text(json.dumps(report,indent=2)+"\n")
    print(f'{report["passed"]}/{report["total"]} passed')
