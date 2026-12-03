-- Una alerta crítica que el tope diario dejó sin enviar al móvil queda marcada para que la Bandeja lo diga.
ALTER TABLE central_alert_watch ADD COLUMN capped_at TEXT;
-- Decisión del usuario (03/12/2026): las alertas que seguían como «solo aviso» de antes de los destinos por escalones se
-- eliminan; si Central la sigue listando, entra como nueva y se le calcula el destino. Lo enviado o en curso no se toca.
-- Lo que ya llegó al móvil o a Telegram no se vuelve a avisar por ese canal: se apunta aquí y se consume al recrearla.
CREATE TABLE central_alert_quiet (key TEXT PRIMARY KEY, phone INTEGER NOT NULL, telegram INTEGER NOT NULL);
INSERT INTO central_alert_quiet (key, phone, telegram)
  SELECT key, phone_notified_at IS NOT NULL, telegram_notified_at IS NOT NULL FROM central_alert_watch
  WHERE state = 'notice' AND closed_at IS NULL AND screen_only = 0 AND (phone_notified_at IS NOT NULL OR telegram_notified_at IS NOT NULL);
DELETE FROM central_alert_watch WHERE state = 'notice' AND closed_at IS NULL AND screen_only = 0;
