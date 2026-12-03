-- Aviso de «resuelta»: `phone_sent` marca el aviso al móvil que de verdad salió (phone_notified_at también se pone al omitirlo);
-- `resolved_confirmed_at` es el primer sondeo posterior al cierre que sigue sin listar la alerta (antirrebote); cada canal avisa
-- una sola vez (`resolved_telegram_at`, `resolved_phone_at`). Horas en UTC.
ALTER TABLE central_alert_watch ADD COLUMN phone_sent INTEGER NOT NULL DEFAULT 0;
ALTER TABLE central_alert_watch ADD COLUMN resolved_confirmed_at TEXT;
ALTER TABLE central_alert_watch ADD COLUMN resolved_telegram_at TEXT;
ALTER TABLE central_alert_watch ADD COLUMN resolved_phone_at TEXT;
-- `private` lo fija `_freeze` cuando el encargo era privado (el aviso de «resuelta» no dice entonces ni el tipo ni el nombre);
-- `resolved_*_tries` cuentan los envíos fallidos o con el móvil ocupado (hasta 3). Lo que ya estaba cerrado al migrar no se avisa nunca.
ALTER TABLE central_alert_watch ADD COLUMN private INTEGER NOT NULL DEFAULT 0;
ALTER TABLE central_alert_watch ADD COLUMN resolved_telegram_tries INTEGER NOT NULL DEFAULT 0;
ALTER TABLE central_alert_watch ADD COLUMN resolved_phone_tries INTEGER NOT NULL DEFAULT 0;
UPDATE central_alert_watch SET resolved_telegram_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now'), resolved_phone_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE closed_at IS NOT NULL;
