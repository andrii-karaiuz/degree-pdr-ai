BEGIN;
ALTER TABLE learner_account ADD COLUMN school_until timestamptz;
ALTER TABLE learner_account ALTER COLUMN password_hash DROP NOT NULL;
ALTER TABLE account_device ADD COLUMN last_seen_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE account_device ADD COLUMN reauthenticated_until timestamptz;
ALTER TABLE school_activation_code ADD COLUMN id uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE;
ALTER TABLE school_activation_code ALTER COLUMN expires_at DROP NOT NULL;
ALTER TABLE school_activation_code ADD COLUMN access_days integer CHECK (access_days BETWEEN 1 AND 3650);
ALTER TABLE school_activation_code ADD COLUMN revoked_at timestamptz;
ALTER TABLE school_activation_code ADD COLUMN issued_at timestamptz NOT NULL DEFAULT now();

CREATE TABLE account_identity (
    account_id uuid NOT NULL REFERENCES learner_account,
    provider text NOT NULL CHECK (provider IN ('email','phone','google')),
    subject text NOT NULL,
    PRIMARY KEY (account_id, provider),
    UNIQUE (provider, subject),
    verified_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE account_challenge (
    id uuid PRIMARY KEY,
    profile_id uuid NOT NULL REFERENCES anonymous_profile,
    session_hash text NOT NULL,
    purpose text NOT NULL,
    channel text NOT NULL,
    destination text NOT NULL,
    subject_account_id uuid REFERENCES learner_account,
    proof text NOT NULL,
    expires_at timestamptz NOT NULL,
    failures integer NOT NULL DEFAULT 0,
    used_at timestamptz
);
CREATE INDEX account_challenge_expiry ON account_challenge(expires_at);

CREATE TABLE account_rate_window (
    bucket text NOT NULL,
    starts_at bigint NOT NULL,
    attempts integer NOT NULL,
    PRIMARY KEY(bucket, starts_at)
);
CREATE INDEX account_rate_expiry ON account_rate_window(starts_at);

CREATE TABLE account_recovery_key (
    account_id uuid NOT NULL REFERENCES learner_account,
    digest text PRIMARY KEY,
    consumed_at timestamptz
);

CREATE TABLE account_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_id uuid REFERENCES learner_account,
    target_id uuid REFERENCES learner_account,
    action text NOT NULL,
    object_id uuid,
    created_at timestamptz NOT NULL DEFAULT now()
);
COMMIT;
