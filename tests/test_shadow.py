import json
import unittest
import httpx
from scripts.shadow_report import CASES, run


class ShadowReportTests(unittest.IsolatedAsyncioTestCase):
    async def test_attribution_exact_match_and_safe_report(self):
        calls = []
        async def upstream(req):
            body = json.loads(req.content)
            calls.append(body)
            i = (len(calls) - 1) // 2
            model = body["model"]
            self.assertEqual(req.headers["authorization"], "Bearer fixture-key")
            self.assertEqual(body["temperature"], 0.1)
            self.assertEqual(body["max_tokens"], 64)
            if i == 1 and model == "groq":
                return httpx.Response(429, json={"private": "never-print-me"})
            fallback = i == 2 and model == "gemini"
            answer = CASES[i]["expected"] + ("0" if i == 0 and model == "groq" else "")
            return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]},
                headers={"X-Nexus-Provider": "groq" if fallback else model,
                         "X-Nexus-Fallback": str(fallback).lower(),
                         "X-Nexus-Cost-Micro-INR": "1000"})
        report = await run("https://gateway.test", "fixture-key", "gemini", "groq",
                           httpx.MockTransport(upstream))
        self.assertEqual(len(calls), 8)
        self.assertEqual([c["model"] for c in calls], ["gemini", "groq"] * 4)
        self.assertEqual(report["primary"]["direct_provider_results"], 3)
        self.assertEqual(report["primary"]["direct_exact_matches"], 3)
        self.assertEqual(report["primary"]["gateway_exact_matches"], 4)
        self.assertEqual(report["primary"]["fallbacks"], 1)
        self.assertEqual(report["shadow"]["direct_exact_matches"], 2)
        self.assertEqual(report["shadow"]["errors"], 1)
        self.assertIsNone(report["shadow"]["observed_nominal_cost_inr"])
        self.assertNotIn("never-print-me", json.dumps(report))
        self.assertNotIn("fixture-key", json.dumps(report))

    async def test_network_and_invalid_provider_are_safe(self):
        async def upstream(req):
            raise httpx.ConnectError("confidential details", request=req)
        report = await run("https://gateway.test", "fixture-key", "gemini", "groq",
                           httpx.MockTransport(upstream))
        self.assertIsNone(report["primary"]["direct_accuracy"])
        self.assertEqual(report["primary"]["errors"], 4)
        self.assertNotIn("confidential details", json.dumps(report))
        with self.assertRaises(ValueError):
            await run("https://gateway.test", "fixture-key", "gemini", "gemini")
