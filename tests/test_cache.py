import unittest
from nexus.cache import SemanticCache, context_key

class CacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_namespace_and_similarity(self):
        a={"model":"auto","temperature":0,"messages":[{"role":"user","content":"Explain binary search using an example"}]}
        b={"model":"auto","temperature":0,"messages":[{"role":"user","content":"Explain binary search with an example"}]}
        q1=context_key("team1",a,a,"cheapest")
        q2=context_key("team1",b,b,"cheapest")
        q3=context_key("team2",b,b,"cheapest")
        cache=SemanticCache(threshold=.96)
        await cache.put(q1,(1.,0.,0.),{"choices":[{"message":{"content":"A"}}]})
        self.assertIsNotNone(await cache.lookup(q2,(.999,.01,0.)))
        self.assertIsNone(await cache.lookup(q3,(1.,0.,0.)))
        self.assertIsNone(await cache.lookup(q2,(0.,1.,0.)))

    async def test_guardrails_and_dynamic_text(self):
        base={"model":"auto","temperature":0,"messages":[{"role":"user","content":"Explain a sort"}]}
        self.assertIsNotNone(context_key("t",base,base,"fastest"))
        for b in [base|{"tools":[{}]}, base|{"stream":True}, base|{"temperature":.5},
                  base|{"messages":[{"role":"user","content":"What is my order status today?"}]}]:
            self.assertIsNone(context_key("t",b,b,"fastest"))
        original=base|{"messages":[{"role":"user","content":"Contact rahul@example.com"}]}
        redacted=base|{"messages":[{"role":"user","content":"Contact [EMAIL]"}]}
        self.assertIsNone(context_key("t",redacted,original,"fastest"))

    async def test_numbers_and_negation_do_not_collide(self):
        cache=SemanticCache()
        def q(x):
            body={"model":"auto","temperature":0,"messages":[{"role":"user","content":x}]}
            return context_key("t",body,body,"fastest")
        await cache.put(q("Calculate 2 plus 2"),(1.,0.),{"answer":4})
        self.assertIsNone(await cache.lookup(q("Calculate 2 plus 3"),(1.,0.)))
        await cache.put(q("Is a cat a mammal"),(0.,1.),{"answer":"yes"})
        self.assertIsNone(await cache.lookup(q("Is a cat not a mammal"),(0.,1.)))
