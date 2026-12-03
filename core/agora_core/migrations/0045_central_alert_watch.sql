-- Central's critical alerts the core watches (by Central's own `key`). The alert's text is data: only the frozen errand
-- (built by the core from a fixed template) is kept, never Central's `href`. A token is stored only as a hash, bound to the
-- alert and to the errand's fingerprint. Times UTC.

CREATE TABLE central_alert_watch (
  key TEXT PRIMARY KEY CHECK (length(key) BETWEEN 1 AND 120),
  kind TEXT NOT NULL CHECK (length(kind) BETWEEN 1 AND 40),
  name TEXT NOT NULL CHECK (length(name) <= 200),
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  closed_at TEXT,
  -- ready: errand frozen and waiting; notice: only a notice (reason says why); sending, sent, unsure (sent without
  -- confirmation, never retried), failed (nothing sent), dismissed, closed (Central no longer lists it).
  state TEXT NOT NULL CHECK (state IN ('ready', 'notice', 'sending', 'sent', 'unsure', 'failed', 'dismissed', 'closed')),
  reason TEXT CHECK (reason IS NULL OR length(reason) <= 200),
  fingerprint TEXT CHECK (fingerprint IS NULL OR length(fingerprint) = 64),
  errand TEXT CHECK (errand IS NULL OR json_valid(errand)),
  token_hash TEXT CHECK (token_hash IS NULL OR length(token_hash) = 64),
  token_expires_at TEXT,
  channel TEXT CHECK (channel IS NULL OR channel IN ('screen', 'agentring', 'telegram')),
  approved_at TEXT
);
CREATE INDEX central_alert_watch_state ON central_alert_watch (state, closed_at);
