BEGIN;

CREATE TABLE problem_report (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    number bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
    account_id uuid NOT NULL REFERENCES learner_account,
    request_id uuid NOT NULL,
    kind text NOT NULL CHECK(kind IN ('question','theory','video','application')),
    category text NOT NULL,
    description text NOT NULL CHECK(length(description) BETWEEN 10 AND 2000),
    context jsonb NOT NULL,
    status text NOT NULL DEFAULT 'new' CHECK(status IN ('new','in_progress','resolved','rejected')),
    revision integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(account_id,request_id)
);
CREATE INDEX problem_report_account_recent ON problem_report(account_id,created_at DESC);
CREATE INDEX problem_report_queue ON problem_report((status='new') DESC,created_at DESC,number DESC);

CREATE TABLE problem_report_event (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    report_id uuid NOT NULL REFERENCES problem_report ON DELETE CASCADE,
    actor_id uuid NOT NULL REFERENCES learner_account,
    status text CHECK(status IN ('in_progress','resolved','rejected')),
    text text NOT NULL DEFAULT '' CHECK(length(text)<=2000),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX problem_report_event_order ON problem_report_event(report_id,id);

CREATE TABLE analytics_consent (
    account_id uuid PRIMARY KEY REFERENCES learner_account,
    granted boolean NOT NULL,
    policy_version text NOT NULL,
    granted_at timestamptz NOT NULL,
    withdrawn_at timestamptz,
    CHECK(granted=(withdrawn_at IS NULL))
);
CREATE TABLE analytics_consent_event (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES learner_account,
    granted boolean NOT NULL,
    policy_version text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX analytics_consent_event_account ON analytics_consent_event(account_id,created_at);

CREATE TABLE optional_answer_timing (
    account_id uuid NOT NULL REFERENCES learner_account,
    attempt_id uuid NOT NULL,
    bucket text NOT NULL CHECK(bucket IN ('under_5s','5_to_15s','15_to_45s','over_45s')),
    expires_at timestamptz NOT NULL,
    PRIMARY KEY(account_id,attempt_id),
    FOREIGN KEY(account_id,attempt_id) REFERENCES learning_attempt(profile_id,attempt_id) ON DELETE CASCADE
);
CREATE INDEX optional_answer_timing_expiry ON optional_answer_timing(expires_at);

ALTER TABLE account_challenge ADD COLUMN registration_analytics_version text;

CREATE FUNCTION clear_deleted_quality_data() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM problem_report WHERE account_id=NEW.id;
    DELETE FROM optional_answer_timing WHERE account_id=NEW.id;
    DELETE FROM analytics_consent_event WHERE account_id=NEW.id;
    DELETE FROM analytics_consent WHERE account_id=NEW.id;
    RETURN NEW;
END;
$$;
CREATE TRIGGER clear_deleted_quality AFTER UPDATE OF deleted_at ON learner_account
    FOR EACH ROW WHEN (OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL)
    EXECUTE FUNCTION clear_deleted_quality_data();

COMMIT;
