-- Rate-limit counters shared by every API process (the serverless deployment).
--
-- On Lambda each warm container is its own process, so the in-memory throttles
-- in security/ would give every container a fresh budget and a cold start would
-- clear it. With DEPLOYMENT=serverless they keep their state here instead: one
-- row per (throttle, key), holding the same per-key state the in-memory version
-- keeps in a dict. The compose deployment never writes to it.
--
-- `key` is "ip:<address>", "account:<email>" or a reviewer id. The serverless
-- tick (app/serverless/tick.py) deletes rows idle for a day; every budget's
-- window, block and decay is far shorter.

BEGIN;

CREATE TABLE throttle_state (
    scope       TEXT        NOT NULL,
    key         TEXT        NOT NULL,
    state       JSONB       NOT NULL DEFAULT '{}'::jsonb,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (scope, key)
);

CREATE INDEX throttle_state_updated_at ON throttle_state (updated_at);

COMMIT;
