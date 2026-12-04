BEGIN;

ALTER TABLE account_challenge
    ADD COLUMN registration_middle_name text NOT NULL DEFAULT '' CHECK (length(registration_middle_name)<=80),
    ADD COLUMN school_code_digest text CHECK (
        school_code_digest IS NULL OR (purpose='register' AND channel='email' AND school_code_digest ~ '^[0-9a-f]{64}$')
    );

-- Preserve existing opt-outs. A name can only be published by explicitly selecting it.
ALTER TABLE learner_account
    ADD COLUMN leaderboard_name_source text NOT NULL DEFAULT 'nickname'
        CHECK (leaderboard_name_source IN ('nickname','name'));

COMMIT;
