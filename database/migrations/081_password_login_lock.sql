BEGIN;

ALTER TABLE learner_account ADD COLUMN login_relock boolean NOT NULL DEFAULT false;
ALTER TABLE study_pilot_participant ADD COLUMN local_password_only boolean NOT NULL DEFAULT false;

-- Unknown logins receive the same feedback as accounts. The key space bounds storage.
CREATE TABLE account_password_decoy (
    bucket integer PRIMARY KEY CHECK (bucket BETWEEN 0 AND 65535),
    login_failures integer NOT NULL DEFAULT 0,
    login_retry_at timestamptz,
    login_relock boolean NOT NULL DEFAULT false
);

COMMIT;
