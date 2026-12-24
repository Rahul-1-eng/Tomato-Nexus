"""Explicit, bounded synthetic provider comparison; never mirrors user traffic."""
import argparse
import asyncio
import json
import os
import time
from pathlib import Path

import httpx

CASES = [
    {"prompt": "Return only the number of minutes in two hours.", "expected": "120"},
    {"prompt": "Name the capital of India, no other text.", "expected": "new delhi"},
    {"prompt": "Return only the result of 17 multiplied by 3.", "expected": "51"},
    {"prompt": "What data structure uses first-in first-out? One word.", "expected": "queue"},
]
PROVIDERS = {"gemini", "groq"}


def normalized(answer):
    return " ".join(answer.casefold().strip().rstrip(".").split())


async def run(url, key, primary, shadow, transport=None):
    if primary == shadow or {primary, shadow} != PROVIDERS:
        raise ValueError("Select Gemini and Groq in either order")
    headers = {"Authorization": "Bearer " + key}
    async with httpx.AsyncClient(timeout=60, transport=transport) as client:
        async def call(case, model):
            start = time.perf_counter()
            result = {"requested": model, "status": None, "exact_match": False,
                      "direct_provider": False, "cost_inr": None}
            try:
                response = await client.post(url.rstrip("/") + "/v1/chat/completions",
                    headers=headers, json={
                        "model": model, "temperature": 0.1, "max_tokens": 64,
                        "messages": [{"role": "user", "content": case["prompt"]}],
                    })
                result["status"] = response.status_code
                if response.status_code == 200:
                    body = response.json()
                    answer = body["choices"][0]["message"].get("content") or ""
                    actual = response.headers.get("X-Nexus-Provider", "unknown")
                    fallback = response.headers.get("X-Nexus-Fallback") == "true"
                    cached = response.headers.get("X-Nexus-Cache") == "HIT"
                    result.update(actual_provider=actual, fallback=fallback, cached=cached,
                        direct_provider=actual == model and not fallback and not cached,
                        exact_match=normalized(answer) == normalized(case["expected"]),
                        estimated_usage=response.headers.get("X-Nexus-Usage-Estimated") == "true")
                    cost = response.headers.get("X-Nexus-Cost-Micro-INR")
                    if cost is not None and int(cost) >= 0:
                        result["cost_inr"] = int(cost) / 1_000_000
            except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError):
                # Never render an exception or response body: it may include sensitive data.
                result["response_error"] = True
            result["latency_ms"] = round((time.perf_counter() - start) * 1000, 2)
            return result

        rows = []
        for i, case in enumerate(CASES):
            # The primary remains authoritative; the shadow is never returned in its place.
            # Alternating order would make shadow precede primary, so latency is descriptive only.
            authoritative = await call(case, primary)
            comparison = await call(case, shadow)
            rows.append({"case": i + 1, "primary": authoritative, "shadow": comparison})

    def stats(side):
        entries = [r[side] for r in rows]
        direct = [r for r in entries if r["direct_provider"] and not r.get("response_error")]
        costs = [r["cost_inr"] for r in entries]
        return {
            "attempts": len(entries),
            "direct_provider_results": len(direct),
            "direct_exact_matches": sum(r["exact_match"] for r in direct),
            "direct_accuracy": sum(r["exact_match"] for r in direct) / len(direct) if direct else None,
            "gateway_exact_matches": sum(r["exact_match"] for r in entries if not r.get("response_error")),
            "mean_latency_ms": round(sum(r["latency_ms"] for r in entries) / len(entries), 2),
            "observed_nominal_cost_inr": round(sum(costs), 6) if all(c is not None for c in costs) else None,
            "fallbacks": sum(bool(r.get("fallback")) for r in entries),
            "errors": sum(r["status"] != 200 or bool(r.get("response_error")) for r in entries),
        }
    return {"kind": "synthetic shadow replay; not mirrored live production traffic",
            "method": "Four fixed public trivia/arithmetic prompts; exact normalized answers, cache bypass via temperature 0.1, max_tokens 64, no client retries; ordered primary then shadow. No raw outputs retained.",
            "primary_model": primary, "shadow_model": shadow,
            "primary": stats("primary"), "shadow": stats("shadow"), "cases": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--primary", choices=sorted(PROVIDERS), required=True)
    parser.add_argument("--shadow", choices=sorted(PROVIDERS), required=True)
    parser.add_argument("--output", type=Path, default=Path("docs/shadow-report.json"))
    parser.add_argument("--run", action="store_true", help="Explicitly authorize eight bounded gateway requests")
    args = parser.parse_args()
    key = os.getenv("SHADOW_TEAM_KEY")
    if not key or not args.run:
        parser.error("Set SHADOW_TEAM_KEY to a limited team and pass --run")
    report = asyncio.run(run(args.url, key, args.primary, args.shadow))
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}, indent=2))
