"""Run an explicit synthetic shadow replay against a deployed gateway.
No raw production traffic or personal data is ever copied. Calls spend the
specified team's bounded gateway budget. The primary answer stays authoritative.
"""
import argparse
import asyncio
import json
import os
import time
from pathlib import Path
import httpx

CASES=[
    {"prompt":"Return only the number of minutes in two hours.","expected":"120"},
    {"prompt":"Name the capital of India, no other text.","expected":"new delhi"},
    {"prompt":"Return only the result of 17 multiplied by 3.","expected":"51"},
    {"prompt":"What data structure uses first-in first-out? One word.","expected":"queue"},
]

async def run(url,key,primary,shadow):
    if primary==shadow:
        raise ValueError("Use distinct model identifiers")
    headers={"Authorization":"Bearer "+key}
    async with httpx.AsyncClient(timeout=50) as client:
        async def call(case,model):
            start=time.perf_counter()
            r=await client.post(url.rstrip("/")+"/v1/chat/completions",headers=headers,json={
              "model":model,"temperature":0,"max_tokens":64,"messages":[{"role":"user","content":case["prompt"]}]})
            elapsed=round((time.perf_counter()-start)*1000,2)
            if r.status_code!=200:
                return {"requested":model,"status":r.status_code,"latency_ms":elapsed,"pass":False}
            body=r.json()
            answer=body["choices"][0]["message"].get("content") or ""
            actual=r.headers.get("X-Nexus-Provider","unknown")
            cost=r.headers.get("X-Nexus-Cost-Micro-INR")
            return {"requested":model,"actual_provider":actual,"status":200,"latency_ms":elapsed,
                    "pass":case["expected"].casefold() in answer.casefold(),
                    "fallback":r.headers.get("X-Nexus-Fallback")=="true",
                    "estimated_usage":r.headers.get("X-Nexus-Usage-Estimated")=="true",
                    "cost_inr":int(cost)/1e6 if cost is not None else None,
                    "trace_id":r.headers.get("X-Nexus-Trace-ID")}
        rows=[]
        for i,case in enumerate(CASES):
            # Production response is never replaced by the shadow result.
            authoritative=await call(case,primary)
            comparison=await call(case,shadow)
            rows.append({"case":i+1,"primary":authoritative,"shadow":comparison})
    def stats(side):
        entries=[r[side] for r in rows]
        cost=[r.get("cost_inr") for r in entries]
        return {"accuracy":sum(r["pass"] for r in entries)/len(entries),
                "mean_latency_ms":sum(r["latency_ms"] for r in entries)/len(entries),
                "cost_inr":sum(cost) if all(c is not None for c in cost) else None,
                "fallbacks":sum(bool(r.get("fallback")) for r in entries),
                "errors":sum(r["status"]!=200 for r in entries)}
    return {"kind":"synthetic shadow replay; not mirrored live production traffic",
            "primary":stats("primary"),"shadow":stats("shadow"),"cases":rows}

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--url",required=True)
    parser.add_argument("--primary",required=True)
    parser.add_argument("--shadow",required=True)
    parser.add_argument("--output",type=Path,default=Path("docs/shadow-report.json"))
    parser.add_argument("--run",action="store_true",help="Explicitly authorize the eight bounded gateway requests")
    args=parser.parse_args()
    key=os.getenv("SHADOW_TEAM_KEY")
    if not key or not args.run:
        parser.error("Set SHADOW_TEAM_KEY to a limited team and pass --run")
    report=asyncio.run(run(args.url,key,args.primary,args.shadow))
    args.output.write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps({k:v for k,v in report.items() if k!="cases"},indent=2))
