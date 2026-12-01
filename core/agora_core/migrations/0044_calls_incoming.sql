-- Recibir llamadas con el agente siempre conectado: la propuesta de la voz («devuélveme la llamada») entra en la
-- Bandeja como una entrada más (kind 'callback') y de cada llamada entrante solo se guarda hora, duración y cómo
-- terminó, nunca lo hablado.
ALTER TABLE calls_event RENAME TO calls_event_old;
CREATE TABLE calls_event (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cursor TEXT NOT NULL UNIQUE CHECK (length(cursor) BETWEEN 1 AND 120),
  kind TEXT NOT NULL CHECK (kind IN ('missed', 'declined', 'ended', 'message', 'callback')),
  call_id TEXT CHECK (call_id IS NULL OR length(call_id) <= 80),
  at TEXT,
  reason TEXT CHECK (reason IS NULL OR length(reason) <= 300),
  text TEXT CHECK (text IS NULL OR length(text) <= 20000),
  state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'done', 'dismissed')),
  created_at TEXT NOT NULL
);
INSERT INTO calls_event (id, cursor, kind, call_id, at, reason, text, state, created_at)
  SELECT id, cursor, kind, call_id, at, reason, text, state, created_at FROM calls_event_old;
DROP TABLE calls_event_old;
CREATE INDEX calls_event_state ON calls_event (state, id);

CREATE TABLE calls_incoming (
  call_id TEXT PRIMARY KEY CHECK (length(call_id) BETWEEN 1 AND 80),
  ended_at TEXT NOT NULL,
  duration_s INTEGER NOT NULL CHECK (duration_s >= 0),
  end_reason TEXT NOT NULL CHECK (length(end_reason) <= 40)
);
CREATE INDEX calls_incoming_ended ON calls_incoming (ended_at);
