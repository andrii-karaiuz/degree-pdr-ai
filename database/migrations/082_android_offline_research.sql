BEGIN;
CREATE TABLE android_offline_receipt (
    account_id uuid NOT NULL REFERENCES learner_account(id) ON DELETE CASCADE,
    operation_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('pilot-survey','pilot-run','pilot-withdraw-behavior','exam')),
    payload_sha256 text NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
    observed_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (account_id, operation_id)
);
COMMIT;
