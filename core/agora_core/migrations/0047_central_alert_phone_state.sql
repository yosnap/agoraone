-- Aviso al móvil de las alertas críticas: la llamada ya salió (un mensaje fallido no vuelve a llamar) y el hash del último
-- código emitido, que no se borra al aprobar o descartar para reconocer una respuesta repetida. Horas en UTC.
ALTER TABLE central_alert_watch ADD COLUMN phone_called_at TEXT;
ALTER TABLE central_alert_watch ADD COLUMN phone_code_hash TEXT;
