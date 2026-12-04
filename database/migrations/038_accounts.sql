BEGIN;
CREATE TABLE learner_account (
    id uuid PRIMARY KEY REFERENCES anonymous_profile(id),
    login text NOT NULL UNIQUE CHECK (login ~ '^[a-z0-9][a-z0-9_.@+-]{2,119}$'),
    password_hash text NOT NULL,
    role text NOT NULL DEFAULT 'learner' CHECK (role IN ('learner','admin')),
    school_access boolean NOT NULL DEFAULT false,
    login_failures integer NOT NULL DEFAULT 0,
    login_retry_at timestamptz,
    code_failures integer NOT NULL DEFAULT 0,
    code_retry_at timestamptz
);
CREATE TABLE account_device (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES learner_account(id),
    device_sha256 text NOT NULL,
    label text NOT NULL,
    slot integer CHECK (slot BETWEEN 1 AND 3),
    session_sha256 text UNIQUE,
    expires_at timestamptz,
    signed_in_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (account_id,device_sha256),
    UNIQUE (account_id,slot),
    CHECK ((slot IS NULL AND session_sha256 IS NULL AND expires_at IS NULL)
        OR (slot IS NOT NULL AND session_sha256 IS NOT NULL AND expires_at IS NOT NULL))
);
CREATE TABLE school_activation_code (
    digest text PRIMARY KEY,
    issued_by uuid NOT NULL REFERENCES learner_account(id),
    expires_at timestamptz NOT NULL,
    redeemed_by uuid REFERENCES learner_account(id),
    redeemed_at timestamptz
);
CREATE TABLE account_admin_event (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    device_id uuid NOT NULL UNIQUE REFERENCES account_device(id),
    created_at timestamptz NOT NULL DEFAULT now()
);
COMMIT;
