-- mail_folder_state: up to which kept UID the sync has re-checked the server's flags (swept in batches,
-- so what the user deleted elsewhere in their own mail client disappears from the inbox too).
ALTER TABLE mail_folder_state ADD COLUMN flags_uid INTEGER NOT NULL DEFAULT 0 CHECK (flags_uid >= 0);
