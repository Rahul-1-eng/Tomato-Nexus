"""Bounded live gateway acceptance checks. Uses no upstream API keys.
Explicit --run creates one evaluation team and sends a few small model calls.
No credentials or raw provider metadata are stored in report.
"""
import argparse
import json
import subprocess
import time
from pathlib import Path

def request(url,path,body=None,key=None,headers=None):
    command=["curl","-sS","--max-time","80","-D","-","-w","\n%{http_code}",url.rstrip("/")+path]
    if key: command.extend(["-H","Authorization: Bearer "+key])
    for k,v in (headers or {}).items(): command.extend(["-H",f"{k}: {v}"])
    if body is not None: command.extend(["-H","Content-Type: application/json","-d",json.dumps(body)])
    raw=subprocess.run(command,capture_output=True,check=True).stdout.decode()
    raw,code=raw.rsplit("\n",1)
    # curl writes every response header block; final header block precedes the body.
    raw=raw.replace("\r\n","\n")
    while raw.startswith("HTTP/") and "\n\n" in raw:
        block,rest=raw.split("\n\n",1)
        response_headers={l.split(":",1)[0].lower():l.split(":",1)[1].strip()
                          for l in block.splitlines()[1:] if ":" in l}
        raw=rest
    return int(code),raw,response_headers

def main(url):
    checks=[]
    def record(name,passed,**facts):
        result={"test":name,"pass":bool(passed),**facts};checks.append(result)
        print(json.dumps(result),flush=True)
    status,body,_=request(url,"/healthz")
    health=json.loads(body);record("health",status==200 and health.get("providers")>=2,health=health)
    status,body,_=request(url,"/api/eval/providers")
    providers=json.loads(body).get("providers",[]);record("providers",status==200 and set(providers)>={"gemini","groq"},providers=providers)
    status,_,_=request(url,"/v1/chat/completions",{"model":"auto","messages":[{"role":"user","content":"test"}]})
    record("authentication",status==401,status=status)
    status,body,_=request(url,"/api/eval/team",{"rpm":15,"budget_inr":5,"token_budget":10000,"blocked_topics":["gambling"]})
    if status!=200:raise RuntimeError("Evaluation team creation failed")
    key=json.loads(body)["api_key"];record("public evaluation team",key.startswith("tn_"),status=status)
    def chat(model,stream=False,extra=None,prompt="Reply with only the number 120."):
        data={"model":model,"max_tokens":256,"temperature":0.1,"stream":stream,"messages":[{"role":"user","content":prompt}]}
        return request(url,"/v1/chat/completions",data,key,extra)
    for model in ["gemini","groq"]:
        status,body,h=chat(model)
        if status==200:
            result=json.loads(body)
            choice=result["choices"][0]["message"].get("content") or ""
            usage=result.get("usage") or {}
            record(model+" completion",h.get("x-nexus-provider")==model and "120" in choice,
                   status=status,actual_provider=h.get("x-nexus-provider"),model=result.get("model"),tokens=usage.get("total_tokens"),
                   fallback=h.get("x-nexus-fallback"),cost_micro_inr=h.get("x-nexus-cost-micro-inr"))
        else:record(model+" completion",False,status=status)
    status,body,h=chat("gemini",extra={"X-Tomato-Chaos":"fail-provider=gemini"})
    record("request-scoped fallback",status==200 and h.get("x-nexus-provider")=="groq" and h.get("x-nexus-fallback")=="true",
           status=status,provider=h.get("x-nexus-provider"),fallback=h.get("x-nexus-fallback"))
    status,body,h=chat("groq",stream=True)
    record("Groq SSE",status==200 and "data: [DONE]" in body and '"content":"120"' in body.replace(" ","") and h.get("x-nexus-provider")=="groq",
           status=status,provider=h.get("x-nexus-provider"),event_count=body.count("data:"))
    status,body,_=chat("auto",prompt="Explain gambling.")
    record("blocked topic",status==400 and json.loads(body).get("error",{}).get("code")=="blocked_topic",status=status)
    status,body,_=request(url,"/api/eval/team",{"budget_inr":0})
    if status==200:
        zero=json.loads(body)["api_key"]
        status,body,_=request(url,"/v1/chat/completions",{"model":"auto","messages":[{"role":"user","content":"test"}]},zero)
        record("zero budget",status==429 and json.loads(body).get("error",{}).get("code")=="budget_exceeded",status=status)
    return {"timestamp_utc":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime()),"live_url":url,"checks":checks,
            "passed":sum(x["pass"] for x in checks),"total":len(checks)}

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--url",required=True);p.add_argument("--run",action="store_true")
    p.add_argument("--output",type=Path,default=Path("docs/live-smoke.json"));args=p.parse_args()
    if not args.run:p.error("Use --run to explicitly perform small live calls.")
    result=main(args.url);args.output.write_text(json.dumps(result,indent=2)+"\n")
    print(f'{result["passed"]}/{result["total"]} passed',flush=True)
