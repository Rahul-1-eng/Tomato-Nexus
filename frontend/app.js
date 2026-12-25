const $ = id => document.getElementById(id);
const set = (id, value) => { $(id).textContent = value; };
const adminHeaders = () => ({"Authorization":"Bearer "+$("admin").value,"Content-Type":"application/json"});
async function json(path, options={}, attempts=1) {
  let last;
  for(let i=0;i<attempts;i++){
    try {
      const response=await fetch(path,options);
      if([502,503,504].includes(response.status))throw Error("Backend is starting");
      const data=await response.json();
      if(!response.ok)throw Error(data.error?.message || data.detail || "HTTP "+ response.status);
      return data;
    } catch(e){last=e; if(i+1<attempts) await new Promise(r=>setTimeout(r,Math.min(5000,1000*(i+1))));}
  }
  throw last;
}
let healthCheck=null;
function health() {
  if(healthCheck)return healthCheck;
  set("health","Connecting · gateway may be waking");
  $("retry-health").disabled=true;
  healthCheck=(async()=>{
    try {
      // Only the harmless health GET retries; submissions are never automatically replayed.
      const h=await json("/healthz",{cache:"no-store"},12);
      if(h.status!=="ok")throw Error("Gateway unhealthy");
      set("health","Gateway ready · "+h.providers+" providers");
      set("connection-detail","Live requests are available. The public evidence remains accessible independently.");
    } catch {
      set("health","Gateway temporarily unavailable");
      set("connection-detail","The free backend may be starting or temporarily unavailable. Explore recorded evidence now, then retry the connection before sending a live request.");
    } finally {
      $("retry-health").disabled=false;
      healthCheck=null;
    }
  })();
  return healthCheck;
}
$("retry-health").onclick=health;
function table(container, headers, rows) {
  const t=document.createElement("table"), th=document.createElement("tr");
  for(const h of headers){const cell=document.createElement("th");cell.textContent=h;th.appendChild(cell);}
  t.appendChild(th);
  for(const row of rows){const tr=document.createElement("tr");for(const v of row){const td=document.createElement("td");td.textContent=v;tr.appendChild(td);}t.appendChild(tr);}
  $(container).replaceChildren(t);
}
let loadedTeams=[];
function fillTeam(){
  const team=loadedTeams.find(x=>x.id===$("team-select").value);
  if(!team)return;
  $("edit-budget").value=team.budget_inr;$("edit-rpm").value=team.rpm;
  $("edit-policy").value=team.policy;$("edit-blocked").value=team.blocked.join(", ");
}
async function refresh(){
  try{
    const [s,t,r]=await Promise.all([json("/api/admin/stats",{headers:adminHeaders()}),json("/api/admin/teams",{headers:adminHeaders()}),json("/api/admin/traces",{headers:adminHeaders()})]);
    set("requests",s.requests);set("latency",s.p95_ms.toFixed(1)+" ms");set("errors",(s.error_rate*100).toFixed(1)+"%");
    set("cache",((s.semantic_hit_rate||0)*100).toFixed(1)+"%");
    const selected=$("team-select").value;
    loadedTeams=t.teams;
    $("team-select").replaceChildren(...t.teams.map(team=>{const o=document.createElement("option");o.value=team.id;o.textContent=team.name;return o;}));
    if(t.teams.some(x=>x.id===selected))$("team-select").value=selected;
    fillTeam();
    table("teams",["Team","Policy","RPM","Budget","Spend"],t.teams.map(x=>[x.name,x.policy,x.rpm,"₹"+x.budget_inr,"₹"+x.spent_inr.toFixed(4)]));
    table("traces",["ID","Provider","HTTP","Latency","Tokens","Cost","Fallback"],r.traces.map(x=>[x.id.slice(0,8),x.provider,x.status,x.latency_ms+"ms",x.prompt_tokens+x.completion_tokens+x.embedding_tokens,"₹"+(x.cost_micro_inr/1e6).toFixed(4),x.fallback?"Yes":"No"]));
    set("status","Connected. No raw chat payloads are displayed in traces.");
  } catch(e){set("status",e.message);}
}
$("connect").onclick=refresh;$("refresh").onclick=refresh;
$("team-form").onsubmit=async e=>{
  e.preventDefault();
  const data=Object.fromEntries(new FormData(e.target));
  data.rpm=Number(data.rpm);data.budget_inr=Number(data.budget_inr);data.blocked_topics=data.blocked_topics.split(",").map(x=>x.trim()).filter(Boolean);
  try{
    const r=await json("/api/admin/teams",{method:"POST",headers:adminHeaders(),body:JSON.stringify(data)});
    set("key-result",r.api_key);$("team-key").value=r.api_key;await refresh();
  }catch(e){set("key-result",e.message);}
};
$("team-select").onchange=fillTeam;
$("update-team-form").onsubmit=async e=>{
  e.preventDefault();const id=$("team-select").value;
  if(!id)return;
  try {
    await json("/api/admin/teams/"+encodeURIComponent(id),{method:"PATCH",headers:adminHeaders(),
      body:JSON.stringify({budget_inr:Number($("edit-budget").value),rpm:Number($("edit-rpm").value),policy:$("edit-policy").value,blocked_topics:$("edit-blocked").value.split(",").map(x=>x.trim()).filter(Boolean)})});
    await refresh();
  }catch(e){set("status",e.message);}
};
$("rotate-key").onclick=async()=>{
  const id=$("team-select").value;
  if(!id||!confirm("Rotate this team's API key? Existing keys will stop working."))return;
  try {let r=await json("/api/admin/teams/"+encodeURIComponent(id)+"/rotate-key",{method:"POST",headers:adminHeaders()});
    set("key-result",r.api_key);$("team-key").value=r.api_key;await refresh();
  }catch(e){set("status",e.message);}
};
function loadSample(failover=false){
  $("model").value="gemini";
  $("chaos").value=failover?"gemini":"";
  $("prompt").value="Explain why a payment AI agent must verify authorization before issuing a refund, in one sentence.";
  $("max-tokens").value="256";
  $("stream").checked=true;
  set("sample-status",failover?"Failover sample loaded: Gemini failure is requested; Groq is expected if available. Press Send request to run it.":"Normal sample loaded: Gemini is preferred. Press Send request to run it.");
}
$("sample-normal").onclick=()=>loadSample(false);
$("sample-failover").onclick=()=>loadSample(true);
function playgroundError(status,data){
  const code=data?.error?.code;
  const advice={
    rate_limit_exceeded:"The team request-rate limit was reached. Wait for the next minute, then try once.",
    token_budget_exceeded:"The team token allowance cannot cover this request's retry reservation. Try a shorter prompt or lower maximum output tokens; the owner can verify the remaining allowance. The suggested demo starts at 10,000 tokens.",
    budget_exceeded:"The team's nominal cost ceiling cannot cover this request. Use a shorter prompt or lower output limit; ask the owner to check the remaining allocation.",
    global_budget_exceeded:"The shared gateway cost ceiling is reached. Ask the owner to review the global ceiling; creating another team will not resolve it.",
    global_token_budget_exceeded:"The shared gateway token ceiling is reached. Ask the owner to review the global allowance; creating another team will not resolve it.",
    invalid_api_key:"This team key is invalid or revoked. Obtain the correct team key from the owner (not an admin or provider key)."
  };
  if(Object.hasOwn(advice,code))return advice[code];
  if(status===429)return "A request limit was reached. Check the team rate, token and cost limits with the owner. This is not proof of an outage.";
  if(status===401)return "Team authentication failed. Enter a valid evaluator team key, not an admin or provider key.";
  if([502,503,504].includes(status))return "The gateway or provider is temporarily unavailable. Allow the service to start, then retry once.";
  return data?.error?.message||"HTTP "+status;
}
$("play-form").onsubmit=async e=>{
  e.preventDefault();const button=e.target.querySelector("button");button.disabled=true;set("route","");set("answer","Requesting gateway…");
  const headers={"Authorization":"Bearer "+$("team-key").value,"Content-Type":"application/json"};
  if($("chaos").value)headers["X-Tomato-Chaos"]="fail-provider="+$("chaos").value;
  const stream=$("stream").checked;
  try{
    const r=await fetch("/v1/chat/completions",{method:"POST",headers,body:JSON.stringify({model:$("model").value,messages:[{role:"user",content:$("prompt").value}],stream,max_tokens:Number($("max-tokens").value)})});
    if(!r.ok){const data=await r.json().catch(()=>null);if([502,503,504].includes(r.status))void health();throw Error(playgroundError(r.status,data));}
    set("route","Provider "+(r.headers.get("X-Nexus-Provider")||"cache")+" · fallback "+(r.headers.get("X-Nexus-Fallback")||"false"));
    if(!stream){const data=await r.json();set("answer",data.choices[0].message.content||JSON.stringify(data,null,2));}
    else{
      const reader=r.body.getReader(),decoder=new TextDecoder();let current="",buffer="",complete=false,interrupted=false;
      set("answer","");
      const onLine=l=>{
        if(!l.startsWith("data:"))return;
        const raw=l.slice(5).trim();
        if(!raw)return;
        if(raw==="[DONE]"){complete=true;return;}
        try{
          const ev=JSON.parse(raw);
          if(ev.error){interrupted=true;current+="\n"+(ev.error.message||"Stream interrupted");}
          else current+=ev.choices?.[0]?.delta?.content||"";
          set("answer",current);
        }catch{interrupted=true;}
      };
      try{
        while(true){const {done,value}=await reader.read();if(done)break;buffer+=decoder.decode(value,{stream:true});
          const lines=buffer.split("\n");buffer=lines.pop();for(const l of lines)onLine(l);
        }
        buffer+=decoder.decode();if(buffer)onLine(buffer);
      }catch{interrupted=true;}
      finally{reader.releaseLock?.();}
      if(!complete||interrupted)set("answer",current+"\n[Incomplete response — no automatic retry]");
    }
    if($("admin").value) await refresh();
  }catch(e){set("answer",e.message);}finally{button.disabled=false;}
};
health();

const control=(path,options={})=>json("/control/api/admin/"+path,{...options,headers:adminHeaders()});
const experimentPath=()=>"prompts/"+encodeURIComponent($("experiment-prompt").value);
const experimentResult=r=>set("experiment-result",JSON.stringify(r,null,2));
$("experiment-form").onsubmit=async e=>{
  e.preventDefault();
  try {experimentResult(await control(experimentPath()+"/experiment",{method:"POST",body:JSON.stringify({
    challenger_version:Number($("experiment-version").value),challenger_percent:Number($("experiment-percent").value)})}));}
  catch(e){set("experiment-result",e.message);}
};
$("experiment-preview").onclick=async()=>{
  try {experimentResult(await control(experimentPath()+"/render",{method:"POST",body:JSON.stringify({
    variables:JSON.parse($("experiment-variables").value),subject:$("experiment-subject").value})}));}
  catch(e){set("experiment-result",e.message);}
};
$("experiment-stop").onclick=async()=>{
  try {experimentResult(await control(experimentPath()+"/experiment/stop",{method:"POST"}));}
  catch(e){set("experiment-result",e.message);}
};
$("prompt-version-form").onsubmit=async e=>{
  e.preventDefault();
  try{const r=await control("prompts",{method:"POST",body:JSON.stringify(Object.fromEntries(new FormData(e.target)))});set("control-result",JSON.stringify(r,null,2));}catch(e){set("control-result",e.message);}
};
$("control-refresh").onclick=async()=>{
  try{const r=await Promise.all([control("prompts"),control("datasets"),control("evals")]);set("control-result",JSON.stringify(r,null,2));}catch(e){set("control-result",e.message);}
};
$("promote-version").onclick=async()=>{
  const form=new FormData($("eval-form"));
  try {const r=await control("prompts/"+encodeURIComponent(form.get("prompt"))+"/promote",{method:"POST",body:JSON.stringify({version:Number(form.get("version_b"))})});set("control-result",JSON.stringify(r,null,2));}catch(e){set("control-result",e.message);}
};
$("eval-form").onsubmit=async e=>{
  e.preventDefault();const form=new FormData(e.target);const button=e.target.querySelector("button");button.disabled=true;
  try{
    const variables=JSON.parse($("case-vars").value);
    await control("datasets",{method:"POST",body:JSON.stringify({name:form.get("dataset"),cases:[{variables,expected:$("expected").value}]})});
    const job=await control("evals",{method:"POST",body:JSON.stringify({prompt:form.get("prompt"),dataset:form.get("dataset"),versions:[Number(form.get("version_a")),Number(form.get("version_b"))],models:[form.get("model_a"),form.get("model_b")]})});
    set("control-result","Evaluation queued: "+job.job_id);
    for(let i=0;i<25;i++){
      await new Promise(r=>setTimeout(r,2000));const status=await control("evals/"+job.job_id);
      set("control-result",JSON.stringify(status,null,2));
      if(!["queued","running"].includes(status.status))break;
    }
  }catch(e){set("control-result",e.message);}finally{button.disabled=false;}
};
$("refund-form").onsubmit=async e=>{
  e.preventDefault();const button=e.target.querySelector("button");button.disabled=true;
  try {
    const data=await json("/demo/refund/chat",{method:"POST",headers:adminHeaders(),body:JSON.stringify({message:$("refund-message").value,confirmed_order_id:$("confirmed-order").value||null})});
    set("refund-result",JSON.stringify(data,null,2));
  }catch(e){set("refund-result",e.message);}finally{button.disabled=false;}
};

// Public evidence is static markup. These controls only switch visible panels: no fetch or mutation.
function showEvidence(prefix,steps,selected,statusId,label){
  if(!steps.includes(selected))return;
  for(const step of steps){
    $(prefix+"-"+step).hidden=step!==selected;
    $(prefix+"-btn-"+step).setAttribute("aria-pressed",String(step===selected));
  }
  set(statusId,label);
}
const evidenceSteps=["routing","eval","refund","benchmark"];
const evidenceLabels={routing:"Showing 01 · Routing & fallback.",eval:"Showing 02 · Prompt evaluation.",refund:"Showing 03 · Safe refunds.",benchmark:"Showing 04 · Benchmarks."};
for(const step of evidenceSteps){$("evidence-btn-"+step).onclick=()=>showEvidence("evidence",evidenceSteps,step,"evidence-status",evidenceLabels[step]);}
showEvidence("evidence",evidenceSteps,"routing","evidence-status",evidenceLabels.routing);
const refundEvidenceSteps=["lookup","unconfirmed","confirmed","duplicate"];
const refundEvidenceLabels={lookup:"Showing recorded lookup.",unconfirmed:"Showing recorded denial without confirmation.",confirmed:"Showing recorded synthetic refund success.",duplicate:"Showing recorded duplicate prevention."};
for(const step of refundEvidenceSteps){$("refund-evidence-btn-"+step).onclick=()=>showEvidence("refund-evidence",refundEvidenceSteps,step,"refund-evidence-status",refundEvidenceLabels[step]);}
showEvidence("refund-evidence",refundEvidenceSteps,"lookup","refund-evidence-status",refundEvidenceLabels.lookup);
