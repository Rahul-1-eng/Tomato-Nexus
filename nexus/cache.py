"""Conservative semantic caching: context and tenant isolation precede vector matching."""
import asyncio
from dataclasses import dataclass
import hashlib
import json
import math
import re
import time
import httpx

DYNAMIC = re.compile(r"\b(today|now|latest|current|tomorrow|yesterday|my account|my order|balance|refund)\b", re.I)
NEGATION = re.compile(r"\b(no|not|never|without|except|cannot|can't|don't|won't|avoid|deny)\b", re.I)
TOKENS = re.compile(r"\w+", re.UNICODE)
NUMBERS = re.compile(r"\d+(?:\.\d+)?")

@dataclass(frozen=True)
class CacheQuery:
    scope: str
    question: str

def context_key(team_id, body, original_body, policy):
    # Never cache tool execution, structured outputs, streams, PII or stochastic responses.
    if body.get("stream") or body.get("tools") or body.get("response_format"):
        return None
    if body.get("temperature", 1) != 0:
        return None
    if body != original_body:
        return None
    messages = body.get("messages", [])
    if not messages or messages[-1].get("role") != "user" or not isinstance(messages[-1].get("content"), str):
        return None
    question = messages[-1]["content"].strip()
    if not question or DYNAMIC.search(question):
        return None
    if any(m.get("role") == "tool" or m.get("tool_calls") for m in messages):
        return None
    context = {k: v for k, v in body.items() if k != "messages"}
    context["history"] = messages[:-1]
    # Include every allowed request parameter, team, model and route policy in the namespace.
    encoded = json.dumps([team_id, policy, context], sort_keys=True, ensure_ascii=False)
    return CacheQuery(hashlib.sha256(encoded.encode()).hexdigest(), question)

def cosine(a, b):
    if not a or len(a) != len(b):
        return -1
    aa = math.sqrt(sum(v*v for v in a))
    bb = math.sqrt(sum(v*v for v in b))
    return sum(x*y for x,y in zip(a,b)) / (aa*bb) if aa and bb else -1

def compatible(a, b):
    if NUMBERS.findall(a) != NUMBERS.findall(b):
        return False
    if CounterNegations(a) != CounterNegations(b):
        return False
    x, y = set(TOKENS.findall(a.casefold())), set(TOKENS.findall(b.casefold()))
    return len(x & y) / max(1, len(x | y)) >= .50

def CounterNegations(text):
    return sorted(word.casefold() for word in NEGATION.findall(text))

@dataclass
class Entry:
    scope: str
    question: str
    vector: tuple[float, ...]
    response: dict
    expires_at: float

class SemanticCache:
    def __init__(self, threshold=.96, ttl=300, capacity=1000):
        if not .9 <= threshold <= 1 or not 1 <= ttl <= 86400:
            raise ValueError("Invalid semantic cache configuration")
        self.threshold, self.ttl, self.capacity = threshold, ttl, capacity
        self.entries = []
        self.lock = asyncio.Lock()
        self.hits = self.misses = 0

    async def lookup(self, query, vector):
        async with self.lock:
            now = time.monotonic()
            self.entries = [e for e in self.entries if e.expires_at > now]
            candidates = [e for e in self.entries if e.scope == query.scope and compatible(e.question, query.question)]
            best = max(candidates, key=lambda e: cosine(e.vector, vector), default=None)
            if best and cosine(best.vector, vector) >= self.threshold:
                self.hits += 1
                return json.loads(json.dumps(best.response))
            self.misses += 1
            return None

    async def put(self, query, vector, result):
        if not vector or any(not math.isfinite(v) for v in vector):
            return
        async with self.lock:
            self.entries = [e for e in self.entries if e.expires_at > time.monotonic()
                            and not (e.scope == query.scope and e.question == query.question)]
            self.entries.append(Entry(query.scope, query.question, tuple(vector),
                                      json.loads(json.dumps(result)), time.monotonic() + self.ttl))
            self.entries = self.entries[-self.capacity:]

    def hit_rate(self):
        return self.hits / max(1, self.hits + self.misses)

class GeminiEmbedder:
    def __init__(self, provider, model, price_micro):
        self.provider, self.model, self.price_micro = provider, model, price_micro
    def max_cost(self, tokens):
        return (tokens * self.price_micro + 999_999) // 1_000_000
    async def embed(self, client, text):
        r = await client.post(self.provider.base_url.rstrip("/") + "/embeddings",
                              headers={"Authorization": f"Bearer {self.provider.api_key}"},
                              json={"model":self.model,"input":text})
        r.raise_for_status()
        data = r.json()
        v = data["data"][0]["embedding"]
        if not isinstance(v, list) or not v or any(not isinstance(x, (int, float)) or not math.isfinite(x) for x in v):
            raise ValueError("Invalid embedding")
        usage = data.get("usage", {}).get("prompt_tokens")
        if not isinstance(usage, int) or usage < 0:
            usage = None
        return tuple(v), usage
