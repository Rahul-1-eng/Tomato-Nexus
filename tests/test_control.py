import unittest
import os
import httpx
from nexus.control import create_control

class ControlTests(unittest.IsolatedAsyncioTestCase):
    async def test_prompt_promotion_and_two_by_two_background_eval(self):
        calls=[]
        async def upstream(req):
            import json
            body=json.loads(req.content)
            self.assertEqual(req.headers["authorization"],"Bearer eval-key")
            calls.append(body)
            return httpx.Response(200,json={"model":body["model"],"choices":[{"message":{"content":"expected answer"}}]},
                headers={"X-Nexus-Cost-Micro-INR":"1000","X-Nexus-Trace-ID":"fixture"})
        app=create_control("https://gateway.test","eval-key","admin",httpx.MockTransport(upstream))
        h={"Authorization":"Bearer admin"}
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://control") as c:
                for version,template in [(1,"Explain ${topic}"),(2,"Briefly explain ${topic}")]:
                    r=await c.post("/api/admin/prompts",headers=h,json={"name":"help","template":template})
                    self.assertEqual(r.json()["version"],version)
                await c.post("/api/admin/prompts/help/promote",headers=h,json={"version":2})
                r=await c.post("/api/admin/prompts/help/render",headers=h,json={"variables":{"topic":"trees"}})
                self.assertEqual(r.json(),{"version":2,"prompt":"Briefly explain trees"})
                await c.post("/api/admin/datasets",headers=h,json={"name":"fixture","cases":[{"variables":{"topic":"trees"},"expected":"expected"}]})
                r=await c.post("/api/admin/evals",headers=h,json={"prompt":"help","versions":[1,2],"models":["gemini","groq"],"dataset":"fixture"})
                self.assertEqual(r.status_code,202,r.text)
                await app.state.registry.queue.join()
                result=(await c.get("/api/admin/evals/"+r.json()["job_id"],headers=h)).json()
                self.assertEqual(result["status"],"complete")
                self.assertEqual(len(result["report"]),4)
                self.assertEqual(len(calls),4)
                self.assertTrue(all(row["accuracy"]==1 for row in result["report"]))
                self.assertEqual((await c.post("/api/admin/prompts",json={"name":"bad","template":"bad"})).status_code,401)

    async def test_experiment_is_explicit_stable_and_reversible(self):
        from nexus.control import experiment_version
        import json
        calls=[]
        async def upstream(req):
            calls.append(req)
            raise AssertionError("Rendering an experiment must not call a model")
        app=create_control("https://gateway.test","eval-key","admin",httpx.MockTransport(upstream),database_url="")
        h={"Authorization":"Bearer admin"}
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://control") as c:
                base="/api/admin/prompts"
                for template in ["Old ${topic}","New ${topic}","Third ${topic}"]:
                    self.assertEqual((await c.post(base,headers=h,json={"name":"cohort","template":template})).status_code,200)
                path=base+"/cohort/experiment"
                self.assertEqual((await c.post(path,json={"challenger_version":2,"challenger_percent":25})).status_code,401)
                for v in [1,4]:
                    self.assertIn((await c.post(path,headers=h,json={"challenger_version":v,"challenger_percent":25})).status_code,[400,404])
                cfg=(await c.post(path,headers=h,json={"challenger_version":2,"challenger_percent":25})).json()["experiment"]
                subjects=[f"synthetic-{i}" for i in range(1000)]
                old={s:experiment_version(cfg,s) for s in subjects}
                self.assertTrue(190<=sum(v==2 for v in old.values())<=310)
                repeat=(await c.post(path,headers=h,json={"challenger_version":2,"challenger_percent":25})).json()["experiment"]
                self.assertEqual(repeat,cfg)
                higher=(await c.post(path,headers=h,json={"challenger_version":2,"challenger_percent":60})).json()["experiment"]
                self.assertEqual(higher["id"],cfg["id"])
                new={s:experiment_version(higher,s) for s in subjects}
                self.assertTrue(all(new[s]==2 for s in subjects if old[s]==2))
                self.assertTrue(530<=sum(v==2 for v in new.values())<=670)
                render=base+"/cohort/render"
                variables={"topic":"trees"}
                self.assertEqual((await c.post(render,headers=h,json={"variables":variables})).json(),{"version":1,"prompt":"Old trees"})
                for subject in [next(s for s in subjects if new[s]==1),next(s for s in subjects if new[s]==2)]:
                    r=(await c.post(render,headers=h,json={"variables":variables,"subject":subject})).json()
                    self.assertEqual(r["version"],new[subject])
                    self.assertEqual(r["experiment_id"],higher["id"])
                    self.assertEqual(r["variant"],"challenger" if new[subject]==2 else "control")
                    self.assertNotIn(subject,json.dumps(app.state.registry.experiments))
                self.assertEqual((await c.post(render,headers=h,json={"variables":variables,"subject":"email@example.com"})).status_code,422)
                self.assertEqual((await c.post(path+"/stop",headers=h)).json()["experiment"],None)
                self.assertEqual((await c.post(render,headers=h,json={"variables":variables,"subject":"synthetic-17"})).json()["version"],1)
                await c.post(path,headers=h,json={"challenger_version":3,"challenger_percent":50})
                await c.post(base+"/cohort/promote",headers=h,json={"version":2})
                self.assertIsNone((await c.get(path,headers=h)).json()["experiment"])
                self.assertEqual((await c.post(render,headers=h,json={"variables":variables,"subject":"synthetic-17"})).json()["version"],2)
                self.assertEqual(calls,[])

    async def test_eval_distinguishes_direct_fallback_cache_and_errors(self):
        import json
        async def upstream(req):
            body=json.loads(req.content)
            case=body["messages"][0]["content"].split()[-1]
            if case=="error":
                return httpx.Response(503,json={"error":"unavailable"})
            headers={"X-Nexus-Cost-Micro-INR":"1000"}
            if case=="direct":
                headers["X-Nexus-Provider"]=body["model"]
                headers["X-Nexus-Fallback"]="false"
            elif case=="fallback":
                headers["X-Nexus-Provider"]="different-provider"
                headers["X-Nexus-Fallback"]="true"
            elif case=="cache":
                headers["X-Nexus-Cache"]="HIT"
            return httpx.Response(200,json={"model":body["model"],"choices":[{"message":{"content":"expected"}}]},headers=headers)
        app=create_control("https://gateway.test","eval-key","admin",httpx.MockTransport(upstream),database_url="")
        h={"Authorization":"Bearer admin"}
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://control") as c:
                for template in ["A ${kind}","B ${kind}"]:
                    await c.post("/api/admin/prompts",headers=h,json={"name":"test","template":template})
                await c.post("/api/admin/datasets",headers=h,json={"name":"fixture","cases":[{"variables":{"kind":x},"expected":"expected"} for x in ["direct","fallback","cache","unknown","error"]]})
                r=await c.post("/api/admin/evals",headers=h,json={"prompt":"test","versions":[1,2],"models":["gemini","groq"],"dataset":"fixture"})
                await app.state.registry.queue.join()
                report=(await c.get("/api/admin/evals/"+r.json()["job_id"],headers=h)).json()["report"]
                self.assertEqual(len(report),4)
                for row in report:
                    self.assertEqual(row["accuracy"],.8)
                    self.assertEqual(row["direct_cases"],1)
                    self.assertEqual(row["direct_accuracy"],1)
                    self.assertEqual((row["fallback_cases"],row["cache_hit_cases"],row["error_cases"]),(1,1,1))
                    self.assertEqual(sum(bool(d.get("direct")) for d in row["details"]),1)

    @unittest.skipUnless(os.environ.get("NEXUS_TEST_DATABASE_URL"), "Requires disposable PostgreSQL")
    async def test_experiment_persists_across_control_restart(self):
        from scripts.benchmark_network import disposable_database
        db_url=disposable_database()
        h={"Authorization":"Bearer admin"}
        base="/api/admin/prompts"
        async def upstream(req):
            raise AssertionError("No real request needed")
        def app():
            return create_control("https://gateway.test","key","admin",httpx.MockTransport(upstream),database_url=db_url)
        one=app()
        async with one.router.lifespan_context(one):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=one),base_url="http://control") as c:
                for template in ["Control ${topic}","Challenger ${topic}"]:
                    self.assertEqual((await c.post(base,headers=h,json={"name":"persisted-cohort","template":template})).status_code,200)
                expected=(await c.post(base+"/persisted-cohort/experiment",headers=h,json={"challenger_version":2,"challenger_percent":37})).json()
                assignment=(await c.post(base+"/persisted-cohort/render",headers=h,json={"variables":{"topic":"example"},"subject":"synthetic-123"})).json()
        two=app()
        async with two.router.lifespan_context(two):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=two),base_url="http://control") as c:
                self.assertEqual((await c.get(base+"/persisted-cohort/experiment",headers=h)).json(),expected)
                self.assertEqual((await c.post(base+"/persisted-cohort/render",headers=h,json={"variables":{"topic":"example"},"subject":"synthetic-123"})).json(),assignment)
                self.assertIsNone((await c.post(base+"/persisted-cohort/experiment/stop",headers=h)).json()["experiment"])
