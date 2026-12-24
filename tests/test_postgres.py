import asyncio
import os
import unittest
from nexus.postgres_store import PostgresStore
from nexus.store import LimitError

@unittest.skipUnless(os.environ.get("NEXUS_TEST_DATABASE_URL"),"Requires isolated PostgreSQL test branch")
class PersistentBudgetTests(unittest.IsolatedAsyncioTestCase):
    async def test_multiple_instances_share_atomic_reservations(self):
        url=os.environ["NEXUS_TEST_DATABASE_URL"]
        a=PostgresStore(url)
        b=PostgresStore(url)
        await a.start()
        await b.start()
        try:
            t,key=await a.create_team(budget_inr=1,token_budget=100,rpm=60,name="test only")
            self.assertEqual((await b.authenticate(key)).id,t.id)
            async def reserve(i):
                try: return await (a if i%2 else b).reserve(key,t.id,30,400_000)
                except LimitError: return None
            accepted=[r for r in await asyncio.gather(*(reserve(i) for i in range(50))) if r]
            self.assertEqual(len(accepted),2)
            for r in accepted:
                await a.settle(r,10,100_000)
                await b.settle(r,10,100_000)
            actual=await b.authenticate(key)
            self.assertEqual((actual.spent,actual.tokens,actual.reserved,actual.reserved_tokens),(200_000,20,0,0))
            # Across distinct tenants, a shared global ceiling must also hold.
            async with a.pool.acquire() as conn:
                total=await conn.fetchrow("SELECT spent,reserved FROM nexus_global_usage WHERE singleton")
            a.global_budget=b.global_budget=total["spent"]+total["reserved"]+500_000
            u,ku=await a.create_team(budget_inr=1,token_budget=100,rpm=60,name="cross-tenant A")
            v,kv=await b.create_team(budget_inr=1,token_budget=100,rpm=60,name="cross-tenant B")
            async def cross(store,team,key):
                try:
                    return await store.reserve(key,team.id,10,300_000)
                except LimitError as exc:
                    self.assertEqual(exc.code,"global_budget_exceeded")
                    return None
            pairs=await asyncio.gather(cross(a,u,ku),cross(b,v,kv))
            winners=[r for r in pairs if r]
            self.assertEqual(len(winners),1)
            await asyncio.gather(a.settle(winners[0],5,100_000),b.settle(winners[0],5,100_000))
            # Rotation immediately revokes the old key across both gateway instances.
            replacement=await a.rotate_key(u.id)
            self.assertIsNone(await b.authenticate(ku))
            self.assertEqual((await b.authenticate(replacement)).id,u.id)
            with self.assertRaises(LimitError) as revoked:
                await b.reserve(ku,u.id,1,1)
            self.assertEqual(revoked.exception.code,"invalid_api_key")
            async with b.pool.acquire() as conn:
                actual=await conn.fetchrow("SELECT spent,reserved FROM nexus_global_usage WHERE singleton")
            self.assertEqual(actual["spent"],total["spent"]+100_000)
            self.assertEqual(actual["reserved"],total["reserved"])
        finally:
            await a.close()
            await b.close()
