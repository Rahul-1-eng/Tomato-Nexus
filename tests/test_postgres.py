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
        finally:
            await a.close()
            await b.close()
