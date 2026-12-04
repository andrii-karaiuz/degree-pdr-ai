BEGIN;

ALTER TABLE account_challenge
    ADD COLUMN registration_terms_version text,
    ADD COLUMN registration_terms_at timestamptz,
    ADD CHECK ((registration_terms_version IS NULL) = (registration_terms_at IS NULL));

CREATE TABLE account_terms_acceptance (
    account_id uuid NOT NULL REFERENCES learner_account,
    terms_version text NOT NULL CHECK (terms_version ~ '^[A-Za-z0-9._-]{1,40}$'),
    accepted_at timestamptz NOT NULL,
    PRIMARY KEY(account_id,terms_version)
);

COMMIT;
