-- Lo que vuelve del móvil en el módulo Llamadas: eventos del relé (perdidas, rechazadas, mensajes) y el resultado de
-- cada llamada hecha desde AgoraOne. Son datos, nunca instrucciones: ninguna fila dispara una acción por sí sola.
CREATE TABLE calls_event (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cursor TEXT NOT NULL UNIQUE CHECK (length(cursor) BETWEEN 1 AND 120),
  kind TEXT NOT NULL CHECK (kind IN ('missed', 'declined', 'ended', 'message')),
  call_id TEXT CHECK (call_id IS NULL OR length(call_id) <= 80),
  at TEXT,
  reason TEXT CHECK (reason IS NULL OR length(reason) <= 300),
  text TEXT CHECK (text IS NULL OR length(text) <= 20000),
  state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'done', 'dismissed')),
  created_at TEXT NOT NULL
);
CREATE INDEX calls_event_state ON calls_event (state, id);

-- Resultado de una llamada hecha desde AgoraOne: la transcripción solo llega aquí, del resultado de la herramienta `call`.
-- `owner` es quien confirmó la tarjeta de Watson (NULL si la hizo una regla). `turn_state` lleva el turno de Watson que
-- lee la transcripción: pending (se lanza solo), manual (lo lanza el usuario con «Revisar la llamada»), running y done.
CREATE TABLE calls_result (
  call_id TEXT PRIMARY KEY CHECK (length(call_id) BETWEEN 1 AND 80),
  owner TEXT CHECK (owner IS NULL OR length(owner) = 64),
  rule TEXT NOT NULL CHECK (length(rule) BETWEEN 1 AND 60),
  transcript TEXT NOT NULL DEFAULT '' CHECK (length(transcript) <= 20000),
  created_at TEXT NOT NULL,
  turn_state TEXT NOT NULL DEFAULT 'manual' CHECK (turn_state IN ('pending', 'manual', 'running', 'done')),
  turn_owner TEXT CHECK (turn_owner IS NULL OR length(turn_owner) = 64),
  conversation_id INTEGER,
  turn_events TEXT NOT NULL DEFAULT '[]'
);
