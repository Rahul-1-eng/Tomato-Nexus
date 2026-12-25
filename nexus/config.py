from dataclasses import dataclass
import os

@dataclass(frozen=True, slots=True)
class Provider:
    name: str
    base_url: str
    api_key: str
    model: str
    input_micro_inr_per_million: int
    output_micro_inr_per_million: int
    quality_rank: int
    latency_rank: int
    max_token_field: str = "max_tokens"

    def cost(self, prompt: int, completion: int) -> int:
        numerator = prompt * self.input_micro_inr_per_million + completion * self.output_micro_inr_per_million
        return (numerator + 999_999) // 1_000_000

@dataclass(frozen=True)
class Settings:
    providers: tuple[Provider, ...]
    enable_eval: bool = False
    admin_key: str = ""
    request_timeout: float = 40
    retry_delay: float = .12
    max_teams: int = 200
    global_budget_micro_inr: int = 100_000_000
    global_token_budget: int = 500_000
    embedding_model: str = ""
    embedding_price_micro: int = 0
    cache_threshold: float = .96
    cache_ttl: int = 300
    database_url: str = ""
    upstream_pool_shards: int = 1

def settings_from_env() -> Settings:
    # Pricing is a deployment configuration, not an invented provider quote.
    # Micro-INR per million tokens uses integer arithmetic at the accounting boundary.
    providers = []
    for name, endpoint, field, quality, latency in (
        ("gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "max_tokens", 0, 1),
        ("groq", "https://api.groq.com/openai/v1", "max_completion_tokens", 1, 0),
    ):
        prefix = name.upper()
        key = os.getenv(prefix + "_API_KEY", "")
        if not key:
            continue
        model = os.getenv(prefix + "_MODEL")
        inp = os.getenv(prefix + "_INPUT_MICRO_INR_PER_MILLION")
        out = os.getenv(prefix + "_OUTPUT_MICRO_INR_PER_MILLION")
        if not model or inp is None or out is None:
            raise ValueError(f"Configure {prefix}_MODEL and both token prices before enabling {name}")
        prices = (int(inp), int(out))
        if min(prices) < 0:
            raise ValueError("Token prices cannot be negative")
        providers.append(Provider(name, endpoint, key, model, *prices, quality, latency, field))
    return Settings(tuple(providers),
                    os.getenv("ENABLE_EVAL_HOOKS", "").lower() == "true",
                    os.getenv("NEXUS_ADMIN_KEY", ""),
                    global_budget_micro_inr=int(os.getenv("GLOBAL_BUDGET_MICRO_INR", "100000000")),
                    global_token_budget=int(os.getenv("GLOBAL_TOKEN_BUDGET", "500000")),
                    embedding_model=os.getenv("GEMINI_EMBEDDING_MODEL", ""),
                    embedding_price_micro=int(os.getenv("GEMINI_EMBEDDING_MICRO_INR_PER_MILLION", "0")),
                    cache_threshold=float(os.getenv("CACHE_THRESHOLD", ".96")),
                    cache_ttl=int(os.getenv("CACHE_TTL_SECONDS", "300")),
                    database_url=os.getenv("DATABASE_URL",""),
                    upstream_pool_shards=int(os.getenv("UPSTREAM_POOL_SHARDS","1")))
