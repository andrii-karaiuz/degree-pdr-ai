BEGIN;
ALTER TABLE account_admin_event ADD COLUMN notified_at timestamptz;
ALTER TABLE account_admin_event ADD COLUMN delivery_attempts integer NOT NULL DEFAULT 0;
ALTER TABLE account_admin_event ADD COLUMN retry_after timestamptz;
ALTER TABLE account_admin_event ALTER COLUMN retry_after SET DEFAULT now();
CREATE INDEX account_device_notifications_pending ON account_admin_event(retry_after, id)
    WHERE notified_at IS NULL AND delivery_attempts < 8;
COMMIT;
