-- Aviso al móvil de las alertas críticas de Central: una vez por alerta (marca de aviso), con los intentos de envío que
-- fallaron. El código de seis cifras de la respuesta se guarda solo como hash en `token_hash` (ligado a la alerta y a la
-- huella del encargo), con su caducidad en `token_expires_at`. Horas en UTC.
ALTER TABLE central_alert_watch ADD COLUMN phone_notified_at TEXT;
ALTER TABLE central_alert_watch ADD COLUMN phone_tries INTEGER NOT NULL DEFAULT 0;
