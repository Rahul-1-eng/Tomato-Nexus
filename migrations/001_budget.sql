-- Apply only to a new, isolated Tomato Nexus database using a direct connection.
CREATE TABLE IF NOT EXISTS nexus_teams (
    id text PRIMARY KEY,
    name text NOT NULL,
    policy text NOT NULL CHECK (policy IN ('cheapest','fastest','best_quality')),
    rpm integer NOT NULL CHECK (rpm > 0),
    budget bigint NOT NULL CHECK (budget >= 0),
    token_budget bigint NOT NULL CHECK (token_budget > 0),
    blocked text[] NOT NULL DEFAULT '{}',
    spent bigint NOT NULL DEFAULT 0 CHECK (spent >= 0),
    tokens bigint NOT NULL DEFAULT 0 CHECK (tokens >= 0),
    reserved bigint NOT NULL DEFAULT 0 CHECK (reserved >= 0),
    reserved_tokens bigint NOT NULL DEFAULT 0 CHECK (reserved_tokens >= 0)
);
CREATE TABLE IF NOT EXISTS nexus_keys (
    hash text PRIMARY KEY,
    team_id text NOT NULL REFERENCES nexus_teams(id)
);
CREATE TABLE IF NOT EXISTS nexus_rate_windows (
    key_hash text PRIMARY KEY REFERENCES nexus_keys(hash),
    minute bigint NOT NULL,
    count integer NOT NULL CHECK (count >= 0)
);
CREATE TABLE IF NOT EXISTS nexus_global_usage (
    singleton boolean PRIMARY KEY CHECK (singleton),
    spent bigint NOT NULL DEFAULT 0 CHECK (spent >= 0),
    tokens bigint NOT NULL DEFAULT 0 CHECK (tokens >= 0),
    reserved bigint NOT NULL DEFAULT 0 CHECK (reserved >= 0),
    reserved_tokens bigint NOT NULL DEFAULT 0 CHECK (reserved_tokens >= 0)
);
INSERT INTO nexus_global_usage(singleton) VALUES (TRUE) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS nexus_reservations (
    id text PRIMARY KEY,
    team_id text NOT NULL REFERENCES nexus_teams(id),
    cost bigint NOT NULL CHECK (cost >= 0),
    tokens bigint NOT NULL CHECK (tokens >= 0),
    settled boolean NOT NULL DEFAULT FALSE,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS nexus_unsettled_idx ON nexus_reservations(created_at) WHERE NOT settled;
-- Only metadata, never provider request bodies, raw prompts, keys, or tool arguments.
CREATE TABLE IF NOT EXISTS nexus_trace_inbox (
    id text PRIMARY KEY,
    received_at timestamptz NOT NULL DEFAULT now(),
    payload jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS nexus_traces (
    id text PRIMARY KEY,
    created_at timestamptz NOT NULL,
    team_id text NOT NULL,
    payload jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS nexus_traces_team_time ON nexus_traces(team_id, created_at DESC);
