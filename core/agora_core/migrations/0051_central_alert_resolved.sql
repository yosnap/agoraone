-- Aviso de «resuelta»: `phone_sent` marca el aviso al móvil que de verdad salió (phone_notified_at también se pone al omitirlo);
-- `resolved_confirmed_at` es el primer sondeo posterior al cierre que sigue sin listar la alerta (antirrebote); cada canal avisa
-- una sola vez (`resolved_telegram_at`, `resolved_phone_at`). Horas en UTC.
ALTER TABLE central_alert_watch ADD COLUMN phone_sent INTEGER NOT NULL DEFAULT 0;
ALTER TABLE central_alert_watch ADD COLUMN resolved_confirmed_at TEXT;
ALTER TABLE central_alert_watch ADD COLUMN resolved_telegram_at TEXT;
ALTER TABLE central_alert_watch ADD COLUMN resolved_phone_at TEXT;
