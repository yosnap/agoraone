-- Aviso por Telegram de las alertas críticas de Central (bot propio del usuario). `telegram_link` es una sola fila: el
-- desplazamiento del sondeo (`getUpdates`), el chat y el usuario emparejados y el código de emparejado (solo su hash, con
-- caducidad y un contador de intentos erróneos). Por alerta: la referencia corta que viaja en el botón (nunca la clave de
-- Central), el mensaje enviado y los intentos de envío. Horas en UTC.
CREATE TABLE telegram_link (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  update_offset INTEGER NOT NULL DEFAULT 0,
  chat_id INTEGER,
  user_id INTEGER,
  paired_at TEXT,
  code_hash TEXT CHECK (code_hash IS NULL OR length(code_hash) = 64),
  code_expires_at TEXT,
  code_wrong INTEGER NOT NULL DEFAULT 0
);
INSERT INTO telegram_link (id) VALUES (1);

ALTER TABLE central_alert_watch ADD COLUMN telegram_ref TEXT;
ALTER TABLE central_alert_watch ADD COLUMN telegram_message_id INTEGER;
ALTER TABLE central_alert_watch ADD COLUMN telegram_notified_at TEXT;
ALTER TABLE central_alert_watch ADD COLUMN telegram_tries INTEGER NOT NULL DEFAULT 0;
CREATE UNIQUE INDEX central_alert_watch_telegram_ref ON central_alert_watch (telegram_ref) WHERE telegram_ref IS NOT NULL;
