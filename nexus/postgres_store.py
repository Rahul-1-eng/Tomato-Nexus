"""PostgreSQL adapter. All reserves and settlements are atomic across gateway instances.
Apply migrations separately. This adapter will require an isolated database integration test."""
from dataclasses import replace
from decimal import Decimal
import secrets
import time

from .store import Team, Reservation, MemoryStore, LimitError, key_hash

class PostgresStore:
    def __init__(self, dsn, max_teams=200, global_budget=100_000_000, global_tokens=500_000):
        self.dsn = dsn
        self.pool = None
        self.max_teams, self.global_budget, self.global_tokens = max_teams, global_budget, global_tokens

    async def start(self):
        import asyncpg
        # Pooled Neon endpoints use transaction pooling; disable prepared statement cache.
        self.pool = await asyncpg.create_pool(self.dsn, min_size=0, max_size=10,
                                             command_timeout=15, statement_cache_size=0)

    async def close(self):
        if self.pool:
            await self.pool.close()

    @staticmethod
    def team(row):
        if not row:
            return None
        data = dict(row)
        data["blocked"] = tuple(data["blocked"])
        return Team(**data)

    async def create_team(self, **kwargs):
        # Reuse input validation, only the resulting state is written to SQL.
        validator = MemoryStore(1)
        t, key = await validator.create_team(**kwargs)
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.fetchrow("SELECT singleton FROM nexus_global_usage WHERE singleton FOR UPDATE")
            if await conn.fetchval("SELECT count(*) FROM nexus_teams") >= self.max_teams:
                raise LimitError("team_limit")
            await conn.execute("""INSERT INTO nexus_teams(id,name,policy,rpm,budget,token_budget,blocked)
                                  VALUES ($1,$2,$3,$4,$5,$6,$7)""",
                               t.id,t.name,t.policy,t.rpm,t.budget,t.token_budget,list(t.blocked))
            await conn.execute("INSERT INTO nexus_keys(hash,team_id) VALUES ($1,$2)",key_hash(key),t.id)
        return t,key

    async def authenticate(self,key):
        async with self.pool.acquire() as conn:
            row=await conn.fetchrow("SELECT t.* FROM nexus_teams t JOIN nexus_keys k ON k.team_id=t.id WHERE k.hash=$1",key_hash(key))
            return self.team(row)

    async def reserve(self,key,team_id,tokens,cost):
        kh=key_hash(key)
        minute=int(time.time()//60)
        rid=secrets.token_hex(16)
        # Both operations lock rows in the same order: global row, then tenant row.
        # A single transactional ceiling prevents evaluator keys from overspending across teams.
        async with self.pool.acquire() as conn,conn.transaction():
            total=await conn.fetchrow("SELECT * FROM nexus_global_usage WHERE singleton FOR UPDATE")
            t=await conn.fetchrow("SELECT * FROM nexus_teams WHERE id=$1 FOR UPDATE",team_id)
            if not t or not await conn.fetchval("SELECT EXISTS(SELECT 1 FROM nexus_keys WHERE hash=$1 AND team_id=$2)",kh,team_id):
                raise LimitError("invalid_api_key")
            count=await conn.fetchval("SELECT count FROM nexus_rate_windows WHERE key_hash=$1 AND minute=$2",kh,minute) or 0
            if count>=t["rpm"]:
                raise LimitError("rate_limit_exceeded")
            if total["spent"]+total["reserved"]+cost>self.global_budget:
                raise LimitError("global_budget_exceeded")
            if total["tokens"]+total["reserved_tokens"]+tokens>self.global_tokens:
                raise LimitError("global_token_budget_exceeded")
            if t["tokens"]+t["reserved_tokens"]+tokens>t["token_budget"]:
                raise LimitError("token_budget_exceeded")
            if t["budget"]<=0 or t["spent"]+t["reserved"]+cost>t["budget"]:
                raise LimitError("budget_exceeded")
            await conn.execute("""INSERT INTO nexus_rate_windows(key_hash,minute,count) VALUES ($1,$2,1)
                ON CONFLICT(key_hash) DO UPDATE SET minute=EXCLUDED.minute,count=
                CASE WHEN nexus_rate_windows.minute=EXCLUDED.minute THEN nexus_rate_windows.count+1 ELSE 1 END""",kh,minute)
            await conn.execute("UPDATE nexus_global_usage SET reserved=reserved+$1,reserved_tokens=reserved_tokens+$2 WHERE singleton",cost,tokens)
            await conn.execute("UPDATE nexus_teams SET reserved=reserved+$1,reserved_tokens=reserved_tokens+$2 WHERE id=$3",cost,tokens,team_id)
            await conn.execute("INSERT INTO nexus_reservations(id,team_id,cost,tokens) VALUES ($1,$2,$3,$4)",rid,team_id,cost,tokens)
        return Reservation(team_id,cost,tokens,id=rid)

    async def settle(self,reservation,tokens,cost):
        async with self.pool.acquire() as conn,conn.transaction():
            await conn.fetchrow("SELECT singleton FROM nexus_global_usage WHERE singleton FOR UPDATE")
            await conn.fetchrow("SELECT id FROM nexus_teams WHERE id=$1 FOR UPDATE",reservation.team_id)
            row=await conn.fetchrow("""UPDATE nexus_reservations SET settled=TRUE WHERE id=$1 AND team_id=$2 AND NOT settled
                                    RETURNING cost,tokens""",reservation.id,reservation.team_id)
            if not row:
                return
            args=(row["cost"],row["tokens"],cost,tokens)
            await conn.execute("UPDATE nexus_global_usage SET reserved=reserved-$1,reserved_tokens=reserved_tokens-$2,spent=spent+$3,tokens=tokens+$4 WHERE singleton",*args)
            await conn.execute("UPDATE nexus_teams SET reserved=reserved-$1,reserved_tokens=reserved_tokens-$2,spent=spent+$3,tokens=tokens+$4 WHERE id=$5",*args,reservation.team_id)

    async def rotate_key(self,team_id):
        async with self.pool.acquire() as conn,conn.transaction():
            await conn.fetchrow("SELECT singleton FROM nexus_global_usage WHERE singleton FOR UPDATE")
            if not await conn.fetchval("SELECT EXISTS(SELECT 1 FROM nexus_teams WHERE id=$1)",team_id):
                return None
            await conn.execute("DELETE FROM nexus_rate_windows WHERE key_hash IN (SELECT hash FROM nexus_keys WHERE team_id=$1)",team_id)
            await conn.execute("DELETE FROM nexus_keys WHERE team_id=$1",team_id)
            key="tn_"+secrets.token_urlsafe(32)
            await conn.execute("INSERT INTO nexus_keys(hash,team_id) VALUES ($1,$2)",key_hash(key),team_id)
            return key

    async def list_teams(self):
        async with self.pool.acquire() as conn:
            return [self.team(row) for row in await conn.fetch("SELECT * FROM nexus_teams ORDER BY name,id LIMIT 200")]

    async def update_team(self, team_id, changes):
        async with self.pool.acquire() as conn, conn.transaction():
            old=self.team(await conn.fetchrow("SELECT * FROM nexus_teams WHERE id=$1 FOR UPDATE",team_id))
            if not old:
                return None
            validator=MemoryStore(1)
            t,_=await validator.create_team(
                rpm=changes.get("rpm",old.rpm),
                budget_inr=changes.get("budget_inr",Decimal(old.budget)/1_000_000),
                blocked_topics=changes.get("blocked_topics",old.blocked),
                token_budget=changes.get("token_budget",old.token_budget),
                policy=changes.get("policy",old.policy),name=changes.get("name",old.name))
            row=await conn.fetchrow("UPDATE nexus_teams SET name=$1,policy=$2,rpm=$3,budget=$4,token_budget=$5,blocked=$6 WHERE id=$7 RETURNING *",
                                     t.name,t.policy,t.rpm,t.budget,t.token_budget,list(t.blocked),team_id)
            return self.team(row)
