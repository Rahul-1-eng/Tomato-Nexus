import asyncio
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
import hashlib
import secrets
import time
from typing import Optional

def key_hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()

class LimitError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)

@dataclass(slots=True)
class Team:
    id: str
    name: str
    policy: str
    rpm: int
    budget: int
    token_budget: int
    blocked: tuple[str, ...]
    spent: int = 0
    tokens: int = 0
    reserved: int = 0
    reserved_tokens: int = 0

@dataclass(slots=True)
class Reservation:
    team_id: str
    cost: int
    tokens: int
    done: bool = False
    id: str = ""

class MemoryStore:
    """Single-process development adapter. The database adapter must implement
    the same atomic reserve/settle semantics before multi-instance deployment."""
    def __init__(self, max_teams=200, global_budget=100_000_000, global_tokens=500_000):
        self.lock = asyncio.Lock()
        self.teams: dict[str, Team] = {}
        self.keys: dict[str, str] = {}
        self.windows: dict[str, tuple[int, int]] = {}
        self.max_teams = max_teams
        self.global_budget = global_budget
        self.global_tokens = global_tokens

    async def create_team(self, rpm=60, budget_inr=100, blocked_topics=(), token_budget=100_000,
                          policy="cheapest", name="Evaluation"):
        if not isinstance(rpm, int) or isinstance(rpm, bool) or not 1 <= rpm <= 600:
            raise ValueError("rpm must be between 1 and 600")
        if not isinstance(token_budget, int) or isinstance(token_budget, bool) or not 1 <= token_budget <= 10_000_000:
            raise ValueError("token_budget must be between 1 and 10000000")
        if not isinstance(blocked_topics, (tuple, list)) or len(blocked_topics) > 50 or any(
            not isinstance(s, str) or not s.strip() or len(s) > 120 for s in blocked_topics
        ):
            raise ValueError("blocked_topics must be a list of nonempty strings")
        if policy not in {"cheapest", "fastest", "best_quality"}:
            raise ValueError("invalid policy")
        try:
            budget = Decimal(str(budget_inr))
            if not budget.is_finite() or not 0 <= budget <= 100_000:
                raise ValueError("invalid budget_inr")
        except (InvalidOperation, ValueError):
            raise ValueError("invalid budget_inr") from None
        async with self.lock:
            if len(self.teams) >= self.max_teams:
                raise LimitError("team_limit")
            team = Team(secrets.token_hex(8), str(name)[:100], policy, rpm,
                        int(budget * 1_000_000), token_budget,
                        tuple(s.strip() for s in blocked_topics))
            key = "tn_" + secrets.token_urlsafe(32)
            self.teams[team.id] = team
            self.keys[key_hash(key)] = team.id
            return replace(team), key

    async def authenticate(self, key: str) -> Optional[Team]:
        async with self.lock:
            tid = self.keys.get(key_hash(key))
            return replace(self.teams[tid]) if tid else None

    async def reserve(self, key: str, team_id: str, tokens: int, cost: int):
        async with self.lock:
            team = self.teams[team_id]
            kh = key_hash(key)
            if self.keys.get(kh)!=team_id:
                raise LimitError("invalid_api_key")
            minute = int(time.time() // 60)
            window, count = self.windows.get(kh, (minute, 0))
            count = count if window == minute else 0
            if count >= team.rpm:
                raise LimitError("rate_limit_exceeded")
            self.windows[kh] = (minute, count + 1)
            if sum(t.spent + t.reserved for t in self.teams.values()) + cost > self.global_budget:
                raise LimitError("global_budget_exceeded")
            if sum(t.tokens + t.reserved_tokens for t in self.teams.values()) + tokens > self.global_tokens:
                raise LimitError("global_token_budget_exceeded")
            if team.tokens + team.reserved_tokens + tokens > team.token_budget:
                raise LimitError("token_budget_exceeded")
            if team.budget <= 0 or team.spent + team.reserved + cost > team.budget:
                raise LimitError("budget_exceeded")
            team.reserved += cost
            team.reserved_tokens += tokens
            return Reservation(team.id, cost, tokens)

    async def settle(self, reservation: Reservation, tokens: int, cost: int):
        async with self.lock:
            if reservation.done:
                return
            reservation.done = True
            team = self.teams[reservation.team_id]
            team.reserved -= reservation.cost
            team.reserved_tokens -= reservation.tokens
            team.tokens += tokens
            team.spent += cost

    async def rotate_key(self, team_id):
        async with self.lock:
            if team_id not in self.teams:
                return None
            for kh,owner in list(self.keys.items()):
                if owner==team_id:
                    self.keys.pop(kh)
                    self.windows.pop(kh,None)
            key="tn_"+secrets.token_urlsafe(32)
            self.keys[key_hash(key)]=team_id
            return key

    async def list_teams(self):
        async with self.lock:
            return [replace(t) for t in self.teams.values()]

    async def update_team(self, team_id, changes):
        async with self.lock:
            old = self.teams.get(team_id)
            if not old:
                return None
            # A temporary validator keeps admin and evaluator settings consistent.
            validator = MemoryStore(1)
            validated, _ = await validator.create_team(
                rpm=changes.get("rpm", old.rpm),
                budget_inr=changes.get("budget_inr", Decimal(old.budget) / 1_000_000),
                blocked_topics=changes.get("blocked_topics", old.blocked),
                token_budget=changes.get("token_budget", old.token_budget),
                policy=changes.get("policy", old.policy), name=changes.get("name", old.name))
            old.name, old.policy, old.rpm, old.budget, old.token_budget, old.blocked = (
                validated.name, validated.policy, validated.rpm, validated.budget,
                validated.token_budget, validated.blocked)
            return replace(old)
