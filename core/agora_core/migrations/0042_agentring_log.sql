-- Registro de avisos y llamadas al móvil del módulo Llamadas: cuándo, por qué regla, de qué tipo y cómo acabó.
-- Nunca guarda el texto enviado ni lo dicho por teléfono.
CREATE TABLE calls_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,
  rule TEXT NOT NULL CHECK (length(rule) BETWEEN 1 AND 60),
  kind TEXT NOT NULL CHECK (kind IN ('message', 'call')),
  status TEXT NOT NULL CHECK (status IN ('sent', 'omitted', 'failed', 'busy')),
  motive TEXT CHECK (motive IS NULL OR length(motive) <= 120),
  call_id TEXT CHECK (call_id IS NULL OR length(call_id) <= 80)
);
CREATE INDEX calls_log_at ON calls_log (at);
