const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const {TextDecoder,TextEncoder}=require("node:util");
const source=fs.readFileSync(path.resolve(__dirname,"../frontend/app.js"),"utf8");
const html=fs.readFileSync(path.resolve(__dirname,"../frontend/index.html"),"utf8");

function fixture() {
  const calls=[],elements=new Map(),button={disabled:false};
  for(const match of html.matchAll(/id="([^"]+)"/g))elements.set(match[1],{value:"",checked:false,textContent:"",querySelector:()=>button});
  const get=id=>{assert.ok(elements.has(id),"unexpected DOM id "+id);return elements.get(id);};
  let reply;
  const fetch=async (url,options={})=>{
    calls.push({url,options});
    if(url==="/healthz")return {ok:true,status:200,json:async()=>({status:"ok",providers:2})};
    assert.equal(url,"/v1/chat/completions","unexpected request");
    return reply;
  };
  vm.runInNewContext(source,{document:{getElementById:get},fetch,TextDecoder,TextEncoder,setTimeout,console});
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
