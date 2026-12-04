BEGIN;

CREATE TABLE account_device_session (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id uuid NOT NULL REFERENCES account_device(id) ON DELETE CASCADE,
    session_sha256 text NOT NULL UNIQUE,
    signed_in_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    reauthenticated_until timestamptz
);

CREATE INDEX account_device_session_device_expiry ON account_device_session (device_id, expires_at);

INSERT INTO account_device_session (device_id, session_sha256, signed_in_at, expires_at, reauthenticated_until)
SELECT id, session_sha256, signed_in_at, expires_at, reauthenticated_until
FROM account_device
WHERE slot IS NOT NULL;

ALTER TABLE account_device DROP COLUMN session_sha256, DROP COLUMN expires_at, DROP COLUMN reauthenticated_until;
ALTER TABLE account_device ADD COLUMN browser text, ADD COLUMN platform text;

CREATE VIEW trusted_account_device AS
SELECT id, account_id, label, browser, platform, slot, last_seen_at, trusted_since
FROM account_device
WHERE slot IS NOT NULL;

COMMIT;
