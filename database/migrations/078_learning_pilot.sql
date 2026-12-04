BEGIN;

CREATE TABLE study_pilot_participant (
    account_id uuid PRIMARY KEY REFERENCES learner_account,
    alias text UNIQUE NOT NULL CHECK (alias ~ '^test[1-9][0-9]*$'),
    admission text NOT NULL CHECK (admission IN ('active','pending','reserve')),
    minor boolean NOT NULL DEFAULT false,
    cleared_at timestamptz,
    first_login_at timestamptz,
    participation_version text,
    accepted_at timestamptz,
    withdrawn_at timestamptz,
    questionnaire jsonb,
    CHECK (NOT minor OR admission<>'active' OR cleared_at IS NOT NULL),
    CHECK ((accepted_at IS NULL)=(participation_version IS NULL))
);

CREATE TABLE study_pilot_topic (
    code text PRIMARY KEY,
    topic_id bigint NOT NULL REFERENCES topic,
    section_number integer NOT NULL,
    title text NOT NULL,
    baseline bigint[] NOT NULL CHECK (cardinality(baseline)>0),
    followup bigint[] NOT NULL CHECK (cardinality(followup)>0),
    CHECK (NOT baseline && followup)
);

CREATE TABLE study_pilot_assignment (
    account_id uuid REFERENCES study_pilot_participant,
    topic_code text REFERENCES study_pilot_topic,
    position smallint NOT NULL CHECK (position BETWEEN 1 AND 3),
    assigned char(1) NOT NULL CHECK (assigned IN ('A','B','C')),
    actual char(1) CHECK (actual IN ('A','B','C')),
    lesson_id uuid UNIQUE REFERENCES review_lesson ON DELETE SET NULL,
    review_due date,
    followup_due timestamptz,
    review_reason text,
    PRIMARY KEY(account_id,topic_code),
    UNIQUE(account_id,position),
    UNIQUE(account_id,assigned)
);

CREATE TABLE study_pilot_run (
    run_id uuid PRIMARY KEY REFERENCES learning_run ON DELETE CASCADE,
    account_id uuid NOT NULL,
    topic_code text NOT NULL,
    phase text NOT NULL CHECK (phase IN ('baseline','review','followup')),
    FOREIGN KEY(account_id,topic_code) REFERENCES study_pilot_assignment
);
CREATE UNIQUE INDEX study_pilot_one_assessment ON study_pilot_run(account_id,topic_code,phase) WHERE phase<>'review';
CREATE INDEX study_pilot_run_participant ON study_pilot_run(account_id,topic_code,phase);

COMMIT;
