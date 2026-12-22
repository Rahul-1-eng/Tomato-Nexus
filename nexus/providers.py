import asyncio
from collections import defaultdict
from dataclasses import dataclass
import json
import time
import httpx

@dataclass
class Circuit:
    failures: int = 0
    opened_at: float = 0
    probe: bool = False
    latency: float = 0

class Router:
    def __init__(self, providers, cooldown=20, threshold=3):
        self.providers = providers
        self.circuits = defaultdict(Circuit)
        self.lock = asyncio.Lock()
        self.cooldown = cooldown
        self.threshold = threshold

    async def order(self, policy, requested):
        async with self.lock:
            def rank(p):
                if policy == "fastest":
                    metric = self.circuits[p.name].latency or (p.latency_rank + 1) * 1000
                elif policy == "best_quality":
                    metric = p.quality_rank
                else:
                    metric = p.input_micro_inr_per_million + p.output_micro_inr_per_million
                return (p.model != requested and p.name != requested, metric, p.name)
            return sorted(self.providers, key=rank)

    async def acquire(self, name):
        async with self.lock:
            circuit = self.circuits[name]
            if not circuit.opened_at:
                return True
            if time.monotonic() - circuit.opened_at < self.cooldown or circuit.probe:
                return False
            circuit.probe = True
            return True

    async def finish(self, name, outcome, latency=0):
        async with self.lock:
            circuit = self.circuits[name]
            circuit.probe = False
            if outcome == "ok":
                circuit.failures = 0
                circuit.opened_at = 0
                circuit.latency = latency if not circuit.latency else .8 * circuit.latency + .2 * latency
            elif outcome == "transient":
                circuit.failures += 1
                if circuit.failures >= self.threshold or circuit.opened_at:
                    circuit.opened_at = time.monotonic()

def provider_payload(body, provider, stream, max_tokens):
    # Deliberate allowlist. Arbitrary provider URLs, service tiers and extra_body are not accepted.
    fields = ("messages", "temperature", "top_p", "tools", "tool_choice", "response_format")
    payload = {k: body[k] for k in fields if k in body}
    payload.update(model=provider.model, stream=stream)
    payload[provider.max_token_field] = max_tokens
    if stream:
        payload["stream_options"] = {"include_usage": True}
    return payload

async def open_response(client, provider, payload):
    req = client.build_request("POST", provider.base_url.rstrip("/") + "/chat/completions",
                               headers={"Authorization": f"Bearer {provider.api_key}"}, json=payload)
    return await client.send(req, stream=True)

def extract_usage(payload):
    usage = payload.get("usage") or (payload.get("x_groq") or {}).get("usage")
    if not isinstance(usage, dict):
        return None
    p, c = usage.get("prompt_tokens"), usage.get("completion_tokens")
    if isinstance(p, int) and isinstance(c, int) and p >= 0 and c >= 0:
        return p, c
    return None

async def events(response):
    """Parse SSE events, allowing multi-line data. Non-data heartbeats do not commit output."""
    lines = []
    async for line in response.aiter_lines():
        if not line:
            if lines:
                yield "\n".join(lines)
                lines.clear()
            continue
        if line.startswith("data:"):
            lines.append(line[5:].lstrip(" "))
    if lines:
        yield "\n".join(lines)

def transient(status):
    return status == 429 or status >= 500
