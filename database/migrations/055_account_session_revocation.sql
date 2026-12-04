BEGIN;

ALTER TABLE account_device_session ADD COLUMN revoked_at timestamptz;

COMMIT;
