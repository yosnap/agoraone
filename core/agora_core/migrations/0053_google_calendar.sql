CREATE TABLE google_calendar_account (
  id TEXT PRIMARY KEY CHECK (length(id) = 32),
  label TEXT NOT NULL CHECK (length(label) BETWEEN 1 AND 100),
  client_id TEXT NOT NULL CHECK (length(client_id) BETWEEN 1 AND 250),
  primary_key TEXT NOT NULL UNIQUE CHECK (length(primary_key) = 32)
) WITHOUT ROWID;
