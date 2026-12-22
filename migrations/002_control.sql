-- Isolated Tomato Nexus control-plane data. Run after 001_budget.sql.
-- One control-plane worker owns this registry; gateway workers do not access it.
CREATE TABLE IF NOT EXISTS nexus_control_registry (
    singleton boolean PRIMARY KEY CHECK (singleton),
    payload jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
