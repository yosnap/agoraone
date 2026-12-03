-- Los avisos (no críticos) que el usuario asigna a mano viven solo en pantalla: nunca llegan a Telegram ni a agentring.
ALTER TABLE central_alert_watch ADD COLUMN screen_only INTEGER NOT NULL DEFAULT 0;
