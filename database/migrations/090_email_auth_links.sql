BEGIN;

CREATE TABLE account_email_proof (
    account_id uuid PRIMARY KEY REFERENCES learner_account(id) ON DELETE CASCADE,
    address text NOT NULL,
    verified_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE account_email_link (
    purpose text NOT NULL CHECK (purpose IN ('register','verify','recover')),
    address text NOT NULL,
    profile_id uuid NOT NULL REFERENCES anonymous_profile(id) ON DELETE CASCADE,
    token_sha256 text NOT NULL UNIQUE,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    sent_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    PRIMARY KEY (purpose,address)
);
CREATE INDEX account_email_link_expiry ON account_email_link(expires_at);

CREATE TABLE account_email_quota (
    period text NOT NULL CHECK (period IN ('day','month')),
    starts_at timestamptz NOT NULL,
    attempts integer NOT NULL CHECK (attempts > 0),
    PRIMARY KEY (period,starts_at)
);

COMMIT;
