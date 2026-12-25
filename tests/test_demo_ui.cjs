const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const {TextDecoder,TextEncoder}=require("node:util");
const source=fs.readFileSync(path.resolve(__dirname,"../frontend/app.js"),"utf8");
const html=fs.readFileSync(path.resolve(__dirname,"../frontend/index.html"),"utf8");

function fixture(healthResponses=[], controlReply=null) {
  const calls=[],elements=new Map(),button={disabled:false};
  for(const match of html.matchAll(/id="([^"]+)"/g))elements.set(match[1],{value:"",checked:false,textContent:"",hidden:false,attributes:{},setAttribute(name,value){this.attributes[name]=value;},querySelector:()=>button});
  const get=id=>{assert.ok(elements.has(id),"unexpected DOM id "+id);return elements.get(id);};
  let reply;
  const fetch=async (url,options={})=>{
    calls.push({url,options});
    if(url==="/healthz")return healthResponses.shift()??{ok:true,status:200,json:async()=>({status:"ok",providers:2})};
    if(url.startsWith("/control/api/admin/")&&controlReply)return controlReply(url,options);
    assert.equal(url,"/v1/chat/completions","unexpected request");
    return reply;
  };
  vm.runInNewContext(source,{document:{getElementById:get},fetch,TextDecoder,TextEncoder,setTimeout:(fn)=>setTimeout(fn,0),console});
  const run=async()=>get("play-form").onsubmit({preventDefault(){},target:{querySelector:()=>button}});
  return {get,calls,run,reply:r=>reply=r,button};
}
function response(provider,fallback){
  const encoder=new TextEncoder();
  const chunks=['data: {"choices":[{"delta":{"content":"Refund "}}]}\n\n','data: {"choices":[{"delta":{"content":"requires authorization."}}]}\n\ndata: [DONE]\n\n'];
  return {ok:true,status:200,headers:{get:n=>({"X-Nexus-Provider":provider,"X-Nexus-Fallback":String(fallback)})[n]},
    body:{getReader:()=>({read:async()=>chunks.length?{done:false,value:encoder.encode(chunks.shift())}:{done:true}})}};
}

test("page contains separate team and admin key fields and explicit no-mint samples",()=>{
  assert.match(html,/id="admin" type="password"/);
  assert.match(html,/id="team-key" type="password"/);
  assert.match(html,/type="button" id="sample-normal"/);
  assert.match(html,/type="button" id="sample-failover"/);
  assert.match(html,/token_budget":10000/);
  assert.doesNotMatch(source,/fetch\("\/api\/eval\/team/);
});

test("normal sample only fills fields, preserves team key, and sends on explicit submit",async()=>{
  const f=fixture();
  f.get("team-key").value="tn_fixture_key";
  f.get("sample-normal").onclick();
  assert.equal(f.calls.length,1);
  assert.equal(f.get("team-key").value,"tn_fixture_key");
  assert.equal(f.get("model").value,"gemini");
  assert.equal(f.get("chaos").value,"");
  f.reply(response("gemini",false));
  await f.run();
  assert.equal(f.calls.length,2);
  assert.equal(f.calls[1].options.headers.Authorization,"Bearer tn_fixture_key");
  assert.equal(f.calls[1].options.headers["X-Tomato-Chaos"],undefined);
  assert.equal(JSON.parse(f.calls[1].options.body).max_tokens,256);
  assert.equal(f.get("route").textContent,"Provider gemini · fallback false");
  assert.equal(f.get("answer").textContent,"Refund requires authorization.");
  assert.equal(f.button.disabled,false);
});

test("failover example is an explicit simulation and shows response route",async()=>{
  const f=fixture();
  f.get("team-key").value="tn_fixture_key";
  f.get("sample-failover").onclick();
  assert.equal(f.calls.length,1);
  f.get("max-tokens").value="64";
  f.reply(response("groq",true));
  await f.run();
  assert.equal(f.calls[1].options.headers["X-Tomato-Chaos"],"fail-provider=gemini");
  assert.equal(JSON.parse(f.calls[1].options.body).max_tokens,64);
  assert.equal(f.get("route").textContent,"Provider groq · fallback true");
});

for(const [code,fragment] of [
 ["rate_limit_exceeded","next minute"],
 ["token_budget_exceeded","retry reservation"],
 ["budget_exceeded","nominal cost ceiling"],
 ["global_budget_exceeded","creating another team will not resolve"],
 ["global_token_budget_exceeded","creating another team will not resolve"],
 ["unknown","not proof of an outage"],
 ["invalid_api_key","invalid or revoked"]
]){
  test("limit error " + code+" clears stale route and gives targeted advice", async()=>{
    const f=fixture();
    f.get("sample-normal").onclick();
    f.get("route").textContent="Provider gemini · fallback false";
    f.reply({ok:false,status:code==="invalid_api_key"?401:429,json:async()=>({error:{code,message:"generic error"}})});
    await f.run();
    assert.equal(f.get("route").textContent,"");
    assert.ok(f.get("answer").textContent.includes(fragment),f.get("answer").textContent);
    assert.equal(f.button.disabled,false);
    assert.equal(f.calls.length,2);
  });
}

test("public evidence appears before admin and existing playground, with no credential requirement",()=>{
  assert.ok(html.indexOf('id="recruiter-demo"')<html.indexOf('id="admin"'));
  assert.ok(html.indexOf('id="recruiter-demo"')<html.indexOf('id="playground"'));
  const evidence=html.slice(html.indexOf('id="recruiter-demo"'),html.indexOf('<section class="panel demo-guide"'));
  assert.match(evidence,/no key required/i);
  assert.match(evidence,/recorded test results, not new provider requests/);
  assert.doesNotMatch(evidence,/<(?:form|input|textarea)\b/i);
  assert.doesNotMatch(evidence,/trace_id|team_id|job_id|api_key|tn_[a-zA-Z0-9_-]{16,}/);
  assert.match(evidence,/docs\/public-demo-evidence\.md/);
});

test("public evidence scenarios switch only local state and preserve existing key fields",()=>{
  const f=fixture(),steps=["routing","eval","refund","benchmark"];
  f.get("team-key").value="tn_fixture_key";
  f.get("admin").value="admin_fixture";
  assert.equal(f.get("evidence-routing").hidden,false);
  assert.equal(f.get("evidence-eval").hidden,true);
  for(const step of steps){
    f.get("evidence-btn-"+step).onclick();
    for(const candidate of steps){
      assert.equal(f.get("evidence-"+candidate).hidden,candidate!==step);
      assert.equal(f.get("evidence-btn-"+candidate).attributes["aria-pressed"],String(candidate===step));
    }
  }
  assert.equal(f.calls.length,1,"only pre-existing health check is permitted");
  assert.equal(f.calls[0].url,"/healthz");
  assert.equal(f.get("team-key").value,"tn_fixture_key");
  assert.equal(f.get("admin").value,"admin_fixture");
});

test("recorded refund replay shows confirmation and duplicate denial without submitting",()=>{
  const f=fixture(),steps=["lookup","unconfirmed","confirmed","duplicate"];
  f.get("evidence-btn-refund").onclick();
  for(const step of steps){
    f.get("refund-evidence-btn-"+step).onclick();
    for(const candidate of steps){
      assert.equal(f.get("refund-evidence-"+candidate).hidden,candidate!==step);
      assert.equal(f.get("refund-evidence-btn-"+candidate).attributes["aria-pressed"],String(candidate===step));
    }
  }
  assert.match(f.get("refund-evidence-status").textContent,/duplicate prevention/);
  assert.equal(f.calls.length,1);
  assert.match(html,/explicit_confirmation_required/);
  assert.match(html,/mock_refunded/);
  assert.match(html,/No second refund tool result was recorded/);
  assert.match(html,/No real funds moved/);
});

test("recorded prompt matrix presents all four observed scores and sample caveat",()=>{
  assert.match(html,/data-eval="gemini-v1"[\s\S]*?<td>2\/2<\/td><td>100%<\/td>/);
  assert.match(html,/data-eval="groq-v1"[\s\S]*?<td>1\/2<\/td><td>50%<\/td>/);
  assert.match(html,/data-eval="gemini-v2"[\s\S]*?<td>2\/2<\/td><td>100%<\/td>/);
  assert.match(html,/data-eval="groq-v2"[\s\S]*?<td>2\/2<\/td><td>100%<\/td>/);
  assert.match(html,/tiny sample cannot establish statistical significance/);
  assert.match(html,/usage was estimated in all eight cases/);
});

test("benchmark is a controlled local fixture across all repeated runs, not hosted traffic",()=>{
  for(const [i,overhead] of ["46.06","27.38","22.42"].entries())assert.match(html,new RegExp('data-bench="run-'+(i+1)+'"><th scope="row">Run '+(i+1)+'</th><td>250/250</td><td>50</td><td>'+overhead.replace(".","\\.")+' ms</td>'));
  assert.match(html,/750\/750 simulated streams completed/);
  assert.match(html,/not hosted-network or production-user tests/);
  assert.match(html,/actual live provider latency/);
});

test("recorded live fallback results are clearly identified as historical and scope limited",()=>{
  assert.match(html,/RECORDED LIVE GATEWAY · 22 DEC 2026/);
  assert.match(html,/HTTP 200 · fallback false/);
  assert.match(html,/HTTP 200 · fallback true/);
  assert.match(html,/injected failure for that request only/);
  assert.match(html,/zero-budget rejection \(429\)/);
});

test("evaluator journey surfaces the real playground before protected admin, with a closed operator console",()=>{
  assert.ok(html.indexOf('class="mission-hero"')<html.indexOf('id="recruiter-demo"'));
  assert.ok(html.indexOf('id="playground"')<html.indexOf('id="operator-console"'));
  assert.match(html,/<details class="operator-console" id="operator-console">/);
  assert.match(html,/Educational prototype · Verified live provider tests · Synthetic refunds only/);
  assert.match(html,/24 DEC · REAL PAIRED REPLAY/);
  assert.match(html,/8 RESPONSES/);
  assert.match(html,/Direct model attribution/);
  assert.match(html,/docs\/shadow-report\.json/);
  assert.match(html,/Public evaluator ceilings are ₹1 nominal, 12,000 tokens, 10 RPM/);
});

test("all original functional input and status IDs stay unique",()=>{
  const ids=[...html.matchAll(/id="([^"]+)"/g)].map(m=>m[1]);
  assert.equal(new Set(ids).size,ids.length);
  for(const id of ["admin","team-form","team-key","play-form","requests","latency","control-result","refund-result","traces"]){
    assert.ok(ids.includes(id),id+" missing");
  }
});


test("cold gateway retries only health, independent evidence works, single check in flight",async()=>{
  const f=fixture([{ok:false,status:502},{ok:false,status:503}]);
  assert.match(f.get("health").textContent,/waking/);
  f.get("evidence-btn-eval").onclick();
  assert.equal(f.get("evidence-eval").hidden,false);
  const one=f.get("retry-health").onclick();
  const two=f.get("retry-health").onclick();
  assert.equal(one,two);
  await one;
  assert.equal(f.get("health").textContent,"Gateway ready · 2 providers");
  assert.equal(f.get("retry-health").disabled,false);
  assert.equal(f.calls.length,3);
  assert.ok(f.calls.every(c=>c.url==="/healthz" && !c.options.method));
});

test("exhausted health retries preserve evidence and allow manual retry",async()=>{
  const f=fixture(Array.from({length:12},()=>({ok:false,status:502})));
  await f.get("retry-health").onclick();
  assert.match(f.get("health").textContent,/temporarily unavailable/);
  assert.equal(f.get("retry-health").disabled,false);
  f.get("evidence-btn-refund").onclick();
  assert.equal(f.get("evidence-refund").hidden,false);
  await f.get("retry-health").onclick();
  assert.match(f.get("health").textContent,/Gateway ready/);
  assert.equal(f.calls.length,13);
});

test("Vercel publishes only static frontend and routes exact API namespaces without caching",()=>{
  const config=JSON.parse(fs.readFileSync(path.resolve(__dirname,"../vercel.json"),"utf8"));
  assert.equal(config.outputDirectory,"frontend");
  assert.equal(config.framework,null);
  const paths=["/healthz","/v1/:path*","/api/:path*","/control/:path*","/demo/:path*","/mcp","/mcp/:path*"];
  assert.deepEqual(config.rewrites.map(r=>r.source),paths);
  for(const route of config.rewrites)assert.equal(route.destination,"https://tomato-nexus-gateway.onrender.com"+route.source+(route.source==="/mcp"?"/":""));
  assert.equal(config.trailingSlash,false);
  for(const h of config.headers)assert.deepEqual(h.headers,[{key:"Cache-Control",value:"no-store"}]);
});


test("A/B controls are opt-in, admin scoped and never send a model request",async()=>{
  const f=fixture([],async(url,options)=>({ok:true,status:200,json:async()=>({ok:true})}));
  assert.equal(f.calls.length,1);
  f.get("admin").value="admin_fixture";
  f.get("experiment-prompt").value="test cohort";f.get("experiment-version").value="2";f.get("experiment-percent").value="25";
  f.get("experiment-variables").value='{"topic":"demo"}';f.get("experiment-subject").value="synthetic-001";
  await f.get("experiment-form").onsubmit({preventDefault(){}});
  await f.get("experiment-preview").onclick();
  await f.get("experiment-stop").onclick();
  assert.deepEqual(f.calls.slice(1).map(c=>c.url),[
    "/control/api/admin/prompts/test%20cohort/experiment",
    "/control/api/admin/prompts/test%20cohort/render",
    "/control/api/admin/prompts/test%20cohort/experiment/stop"]);
  assert.ok(f.calls.slice(1).every(c=>c.options.method==="POST"&&c.options.headers.Authorization==="Bearer admin_fixture"));
  assert.deepEqual(JSON.parse(f.calls[1].options.body),{challenger_version:2,challenger_percent:25});
  assert.deepEqual(JSON.parse(f.calls[2].options.body),{variables:{topic:"demo"},subject:"synthetic-001"});
  assert.match(f.get("experiment-result").textContent,/"ok": true/);
});

for(const [label,chunks] of [
  ["early EOF",['data: {"choices":[{"delta":{"content":"partial"}}]}\n\n']],
  ["upstream error",['data: {"choices":[{"delta":{"content":"partial"}}]}\n\ndata: {"error":{"message":"Stream interrupted"}}\n\ndata: [DONE]\n\n']]
]){
  test("playground identifies "+label+" without replaying or discarding partial answer",async()=>{
    const f=fixture();f.get("sample-normal").onclick();
    const encoder=new TextEncoder(),queue=[...chunks];
    f.reply({ok:true,status:200,headers:{get:()=>null},body:{getReader:()=>({
      read:async()=>queue.length?{done:false,value:encoder.encode(queue.shift())}:{done:true}})}});
    await f.run();
    assert.match(f.get("answer").textContent,/partial/);
    assert.match(f.get("answer").textContent,/Incomplete response — no automatic retry/);
    assert.equal(f.calls.length,2);
  });
}
