import asyncio
from collections import deque
from dataclasses import asdict, dataclass
import math

@dataclass
class Trace:
    id: str
    team_id: str
    route: str
    provider: str = ""
    latency_ms: float = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    embedding_tokens: int = 0
    cost_micro_inr: int = 0
    usage_estimated: bool = False
    cache_hit: bool = False
    fallback: bool = False
    status: int = 0
    attempts: int = 0
    partial: bool = False

class TracePipeline:
    """Nonblocking bounded queue; persistent storage is a separate adapter."""
    def __init__(self, capacity=2048):
        self.queue = asyncio.Queue(capacity)
        self.rows = deque(maxlen=5000)
        self.dropped = 0

    def emit(self, trace):
        try:
            self.queue.put_nowait(trace)
        except asyncio.QueueFull:
            self.dropped += 1

    async def worker(self):
        while True:
            trace = await self.queue.get()
            self.rows.append(trace)
            self.queue.task_done()

    def stats(self):
        data = list(self.rows)
        latencies = sorted(r.latency_ms for r in data)
        def percent(p):
            return latencies[max(0, math.ceil(len(latencies) * p) - 1)] if latencies else 0
        spend = {}
        for row in data:
            spend[row.team_id] = spend.get(row.team_id, 0) + row.cost_micro_inr
        return {"requests": len(data), "p50_ms": percent(.5), "p95_ms": percent(.95),
                "error_rate": sum(r.status >= 400 or r.partial for r in data) / max(1, len(data)),
                "spend_by_team_inr": {k: v / 1_000_000 for k, v in spend.items()},
                "dropped": self.dropped, "cache_hits": sum(r.cache_hit for r in data)}

class PostgresTracePipeline(TracePipeline):
    """The gateway only enqueues in memory. The async worker persists metadata with
    bounded retries, and idempotent inserts. No database wait is added to the response."""
    def __init__(self, store, capacity=2048):
        super().__init__(capacity)
        self.store=store
        self.persist_failed=0

    async def worker(self):
        import json
        while True:
            trace=await self.queue.get()
            try:
                payload=json.dumps(asdict(trace))
                for attempt in range(3):
                    try:
                        async with self.store.pool.acquire() as conn:
                            await conn.execute(
                                "INSERT INTO nexus_traces(id,created_at,team_id,payload) VALUES($1,now(),$2,$3::jsonb) ON CONFLICT (id) DO NOTHING",
                                trace.id,trace.team_id,payload)
                        self.rows.append(trace)
                        break
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        if attempt==2:
                            self.persist_failed+=1
                        else:
                            await asyncio.sleep(.15 * (2**attempt))
            finally:
                self.queue.task_done()

    async def snapshot(self):
        async with self.store.pool.acquire() as conn:
            row=await conn.fetchrow("""SELECT count(*) AS requests,
                coalesce(percentile_cont(.5) WITHIN GROUP (ORDER BY (payload->>'latency_ms')::double precision),0) AS p50_ms,
                coalesce(percentile_cont(.95) WITHIN GROUP (ORDER BY (payload->>'latency_ms')::double precision),0) AS p95_ms,
                coalesce(avg(CASE WHEN (payload->>'status')::int>=400 OR (payload->>'partial')::boolean THEN 1.0 ELSE 0.0 END),0) AS error_rate,
                count(*) FILTER (WHERE (payload->>'cache_hit')::boolean) AS cache_hits
                FROM nexus_traces WHERE created_at>=now()-interval '30 days'""")
            spend=await conn.fetch("""SELECT team_id, sum((payload->>'cost_micro_inr')::bigint) AS cost
                FROM nexus_traces WHERE created_at>=now()-interval '30 days' GROUP BY team_id""")
        return {"requests":row["requests"],"p50_ms":float(row["p50_ms"]),"p95_ms":float(row["p95_ms"]),
                "error_rate":float(row["error_rate"]),"cache_hits":row["cache_hits"],
                "spend_by_team_inr":{x["team_id"]:int(x["cost"] or 0)/1_000_000 for x in spend},
                "dropped":self.dropped,"persist_failed":self.persist_failed}
