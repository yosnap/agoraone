-- Token de aprobación propio de Telegram: agentring y Telegram ya no se pisan el token de una misma alerta.
ALTER TABLE central_alert_watch ADD COLUMN telegram_token_hash TEXT;
ALTER TABLE central_alert_watch ADD COLUMN telegram_token_expires_at TEXT;
