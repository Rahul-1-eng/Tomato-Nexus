"""Independent control-plane process for versioned prompts and background evaluations.
Optional PostgreSQL persistence. One control worker per database; interrupted jobs are not replayed automatically."""
import asyncio
import hmac
import hashlib
import json
import os
import secrets
import string
import time
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
import httpx

class PromptInput(BaseModel):
    name: str = Field(min_length=1,max_length=100)
    template: str = Field(min_length=1,max_length=6000)

class Promotion(BaseModel):
    version: int = Field(gt=0)

class Case(BaseModel):
    variables: dict[str,str]
    expected: str = Field(min_length=1,max_length=500)

class Dataset(BaseModel):
    name: str = Field(min_length=1,max_length=100)
    cases: list[Case] = Field(min_length=1,max_length=20)

class Evaluation(BaseModel):
    prompt: str
    versions: list[int] = Field(min_length=2,max_length=2)
    models: list[str] = Field(min_length=2,max_length=2)
    dataset: str

class RenderInput(BaseModel):
    variables: dict[str,str]
    # Opaque synthetic/session identifier, deliberately not an email or name.
    subject: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")

class ExperimentInput(BaseModel):
    challenger_version: int = Field(gt=0)
    challenger_percent: int = Field(ge=1, le=99)

def experiment_version(experiment, subject):
    # Stable assignment without storing any subject or sending it to the LLM.
    digest=hashlib.sha256((experiment["id"]+":"+subject).encode()).digest()
    bucket=int.from_bytes(digest[:8],"big")*100//(1<<64)
    return experiment["challenger_version"] if bucket<experiment["challenger_percent"] else experiment["control_version"]

class Registry:
    def __init__(self, database_url=""):
        self.database_url=database_url
        self.pool=None
        self.prompts={}
        self.active={}
        self.datasets={}
        self.experiments={}
        self.jobs={}
        self.queue=asyncio.Queue(20)
        self.lock=asyncio.Lock()

    async def start(self):
        if not self.database_url:
            return
        import asyncpg
        self.pool=await asyncpg.create_pool(self.database_url,min_size=1,max_size=2,command_timeout=10,statement_cache_size=0)
        try:
            async with self.pool.acquire() as conn:
                raw=await conn.fetchval("SELECT payload FROM nexus_control_registry WHERE singleton")
            if raw:
                state=json.loads(raw) if isinstance(raw,str) else raw
                self.prompts=state.get("prompts",{})
                self.active=state.get("active",{})
                self.datasets=state.get("datasets",{})
                self.experiments=state.get("experiments",{})
                self.jobs=state.get("jobs",{})
                for job_id,job in self.jobs.items():
                    if job["status"]=="running":
                        # A prior worker may have already paid for some calls. Do not replay blindly.
                        job["status"]="interrupted"
                    elif job["status"]=="queued":
                        self.queue.put_nowait(job_id)
                await self.persist()
        except BaseException:
            await self.close()
            raise

    async def close(self):
        if self.pool:
            await self.pool.close()
            self.pool=None

    async def persist(self):
        if not self.pool:
            return
        state=json.dumps({"prompts":self.prompts,"active":self.active,"datasets":self.datasets,"jobs":self.jobs,"experiments":self.experiments})
        async with self.pool.acquire() as conn:
            await conn.execute("""INSERT INTO nexus_control_registry(singleton,payload)
                VALUES(TRUE,$1::jsonb) ON CONFLICT(singleton)
                DO UPDATE SET payload=excluded.payload,updated_at=now()""",state)

    @staticmethod
    def render(template, variables):
        try:
            return string.Template(template).substitute(variables)
        except (KeyError, ValueError):
            raise HTTPException(400,"Missing or invalid template variable") from None

def create_control(gateway_url=None,gateway_key=None,admin_key=None,transport=None,database_url=None):
    db=Registry(os.getenv("DATABASE_URL","") if database_url is None else database_url)
    gateway_url=(gateway_url or os.getenv("GATEWAY_URL","http://127.0.0.1:8000")).rstrip("/")
    gateway_key=gateway_key or os.getenv("EVAL_TEAM_KEY","")
    admin_key=admin_key or os.getenv("NEXUS_ADMIN_KEY","")

    async def worker(client):
        while True:
            job_id=await db.queue.get()
            try:
                async with db.lock:
                    job=db.jobs[job_id]
                    job["status"]="running"
                    await db.persist()
                report=[]
                for version, template in job["templates"]:
                    for model in job["models"]:
                        attempts=[]
                        for case in job["cases"]:
                            begin=time.perf_counter()
                            rendered=db.render(template,case["variables"])
                            try:
                                response=await client.post(gateway_url+"/v1/chat/completions",
                                    headers={"Authorization":"Bearer "+gateway_key},
                                    json={"model":model,"messages":[{"role":"user","content":rendered}],
                                          "temperature":0,"max_tokens":512})
                                response.raise_for_status()
                                result=response.json()
                                answer=result["choices"][0]["message"]["content"] or ""
                                # Use explicit expected-substring scoring; not an LLM judge or claimed general accuracy.
                                actual_model=result.get("model")
                                fallback=response.headers.get("X-Nexus-Fallback")=="true"
                                cost=response.headers.get("X-Nexus-Cost-Micro-INR")
                                actual_provider=response.headers.get("X-Nexus-Provider")
                                cache_hit=response.headers.get("X-Nexus-Cache","").upper()=="HIT"
                                direct=bool(actual_provider==model and not fallback and not cache_hit)
                                attempts.append({"correct":case["expected"].casefold() in answer.casefold(),
                                    "requested_model":model,"actual_model":actual_model,
                                    "fallback":fallback,"actual_provider":actual_provider,"cache_hit":cache_hit,"direct":direct,"latency_ms":round((time.perf_counter()-begin)*1000,2),
                                    "cost_inr":int(cost)/1_000_000 if cost is not None else None,
                                    "usage_estimated":response.headers.get("X-Nexus-Usage-Estimated")=="true",
                                    "trace_id":response.headers.get("X-Nexus-Trace-ID")})
                            except (httpx.HTTPError,ValueError,KeyError,IndexError,TypeError):
                                attempts.append({"correct":False,"error":True,
                                    "latency_ms":round((time.perf_counter()-begin)*1000,2),
                                    "cost_inr":None})
                        known=[a["cost_inr"] for a in attempts if a.get("cost_inr") is not None]
                        direct=[a for a in attempts if a.get("direct")]
                        report.append({"version":version,"model":model,"cases":len(attempts),
                            "accuracy":sum(a["correct"] for a in attempts)/len(attempts),
                            "direct_cases":len(direct),
                            "direct_accuracy":sum(a["correct"] for a in direct)/len(direct) if direct else None,
                            "fallback_cases":sum(bool(a.get("fallback")) for a in attempts),
                            "cache_hit_cases":sum(bool(a.get("cache_hit")) for a in attempts),
                            "error_cases":sum(bool(a.get("error")) for a in attempts),
                            "average_latency_ms":sum(a["latency_ms"] for a in attempts)/len(attempts),
                            "cost_inr":sum(known) if len(known)==len(attempts) else None,"details":attempts})
                async with db.lock:
                    job["report"]=report
                    job["status"]="complete"
                    await db.persist()
            except asyncio.CancelledError:
                raise
            except Exception:
                async with db.lock:
                    db.jobs[job_id]["status"]="failed"
                    try:
                        await db.persist()
                    except Exception:
                        pass
            finally:
                db.queue.task_done()

    @asynccontextmanager
    async def lifespan(app):
        await db.start()
        async with httpx.AsyncClient(transport=transport,timeout=60) as client:
            task=asyncio.create_task(worker(client))
            try: yield
            finally:
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)
                await db.close()

    app=FastAPI(title="Tomato Nexus Control Plane",lifespan=lifespan)
    app.state.registry=db

    def auth(request):
        supplied=request.headers.get("authorization","")
        if not admin_key or not hmac.compare_digest(supplied,"Bearer "+admin_key):
            raise HTTPException(401,"Admin key required")

    @app.get("/healthz")
    async def health():
        return {"status":"ok","registry":"postgres" if db.pool else "development-memory"}

    @app.get("/api/admin/prompts")
    async def list_prompts(request:Request):
        auth(request)
        async with db.lock:
            return {"prompts":[{"name":name,"versions":len(versions),"active_version":db.active[name]}
                               for name,versions in db.prompts.items()]}

    @app.post("/api/admin/prompts")
    async def register(body:PromptInput,request:Request):
        auth(request)
        async with db.lock:
            if body.name not in db.prompts and len(db.prompts)>=100:
                raise HTTPException(429,"Prompt registry full")
            versions=db.prompts.setdefault(body.name,[])
            if len(versions)>=30:
                raise HTTPException(429,"Prompt version limit reached")
            versions.append(body.template)
            db.active.setdefault(body.name,1)
            await db.persist()
            return {"name":body.name,"version":len(versions),"active_version":db.active[body.name]}

    @app.post("/api/admin/prompts/{name}/promote")
    async def promote(name:str,body:Promotion,request:Request):
        auth(request)
        async with db.lock:
            if not 0 < body.version <= len(db.prompts.get(name,[])):
                raise HTTPException(404,"Prompt version not found")
            if db.active[name]!=body.version:
                # Promotion ends the old experiment atomically with the active version.
                db.experiments.pop(name,None)
            db.active[name]=body.version
            await db.persist()
            return {"name":name,"active_version":body.version}

    @app.get("/api/admin/prompts/{name}/experiment")
    async def get_experiment(name:str,request:Request):
        auth(request)
        async with db.lock:
            if name not in db.active:
                raise HTTPException(404,"Prompt not found")
            return {"experiment":db.experiments.get(name)}

    @app.post("/api/admin/prompts/{name}/experiment")
    async def configure_experiment(name:str,body:ExperimentInput,request:Request):
        auth(request)
        async with db.lock:
            if name not in db.active or body.challenger_version>len(db.prompts[name]):
                raise HTTPException(404,"Prompt version not found")
            control=db.active[name]
            if control==body.challenger_version:
                raise HTTPException(400,"Challenger must differ from active version")
            previous=db.experiments.get(name)
            # A weight change retains stable buckets; changing a version starts a new experiment.
            experiment_id=previous["id"] if previous and previous["control_version"]==control and previous["challenger_version"]==body.challenger_version else secrets.token_hex(16)
            experiment={"id":experiment_id,"control_version":control,
                        "challenger_version":body.challenger_version,"challenger_percent":body.challenger_percent}
            db.experiments[name]=experiment
            await db.persist()
            return {"experiment":experiment}

    @app.post("/api/admin/prompts/{name}/experiment/stop")
    async def stop_experiment(name:str,request:Request):
        auth(request)
        async with db.lock:
            if name not in db.active:
                raise HTTPException(404,"Prompt not found")
            db.experiments.pop(name,None)
            await db.persist()
            return {"experiment":None,"active_version":db.active[name]}

    @app.post("/api/admin/prompts/{name}/render")
    async def render(name:str,body:RenderInput,request:Request):
        auth(request)
        async with db.lock:
            if name not in db.active:
                raise HTTPException(404,"Prompt not found")
            version=db.active[name]
            experiment=db.experiments.get(name) if body.subject is not None else None
            if experiment:
                version=experiment_version(experiment,body.subject)
            result={"version":version,"prompt":db.render(db.prompts[name][version-1],body.variables)}
            if experiment:
                result.update(experiment_id=experiment["id"],variant="challenger" if version==experiment["challenger_version"] else "control")
            return result

    @app.get("/api/admin/datasets")
    async def list_datasets(request:Request):
        auth(request)
        async with db.lock:
            return {"datasets":[{"name":name,"cases":len(cases)} for name,cases in db.datasets.items()]}

    @app.post("/api/admin/datasets")
    async def dataset(body:Dataset,request:Request):
        auth(request)
        async with db.lock:
            if body.name not in db.datasets and len(db.datasets)>=100:
                raise HTTPException(429,"Dataset registry full")
            db.datasets[body.name]=[c.model_dump() for c in body.cases]
            await db.persist()
        return {"name":body.name,"cases":len(body.cases)}

    @app.post("/api/admin/evals",status_code=202)
    async def evaluate(body:Evaluation,request:Request):
        auth(request)
        if not gateway_key:
            raise HTTPException(503,"Evaluation gateway key not configured")
        if len(set(body.models))!=2 or len(set(body.versions))!=2:
            raise HTTPException(400,"Use two distinct prompt versions and model IDs")
        async with db.lock:
            versions=db.prompts.get(body.prompt,[])
            if any(v<1 or v>len(versions) for v in body.versions) or body.dataset not in db.datasets:
                raise HTTPException(404,"Prompt versions or dataset not found")
            if len(db.jobs)>=100:
                raise HTTPException(429,"Evaluation history full")
            if db.queue.full():
                raise HTTPException(429,"Evaluation queue full")
            job_id=secrets.token_hex(10)
            db.jobs[job_id]={"status":"queued","templates":[(v,versions[v-1]) for v in body.versions],
                             "models":list(body.models),"cases":list(db.datasets[body.dataset])}
            await db.persist()
            db.queue.put_nowait(job_id)
        return {"job_id":job_id,"status":"queued"}

    @app.get("/api/admin/evals")
    async def list_evals(request:Request):
        auth(request)
        async with db.lock:
            return {"evaluations":[{"job_id":job_id,"status":job["status"]} for job_id,job in db.jobs.items()]}

    @app.get("/api/admin/evals/{job_id}")
    async def result(job_id:str,request:Request):
        auth(request)
        job=db.jobs.get(job_id)
        if not job:
            raise HTTPException(404,"Evaluation job not found")
        return {"job_id":job_id,"status":job["status"],"report":job.get("report",[])}

    return app

app=create_control()
