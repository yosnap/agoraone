-- Lo que dice la alerta (Central escribió el texto: es dato) para que la tarjeta la explique sin enseñar el encargo en bruto.
ALTER TABLE central_alert_watch ADD COLUMN detail TEXT;
