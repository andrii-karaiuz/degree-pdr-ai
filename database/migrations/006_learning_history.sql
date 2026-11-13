BEGIN;
-- Additive learning data. No source question, category, option or QC is edited.
CREATE TABLE anonymous_profile (
    id uuid PRIMARY KEY,
    token_sha256 text NOT NULL UNIQUE CHECK(token_sha256 ~ '^[0-9a-f]{64}$'),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL
);
-- One identity namespace for official questions and practice-only admissions.
CREATE TABLE learning_question_ref (
    question_id bigint PRIMARY KEY,
    release_id bigint NOT NULL REFERENCES bank_release,
    topic_id bigint NOT NULL,
    source_key text NOT NULL,
    FOREIGN KEY(topic_id,release_id) REFERENCES topic(id,release_id),
    UNIQUE(release_id,source_key), UNIQUE(question_id,release_id)
);
INSERT INTO learning_question_ref(question_id,release_id,topic_id,source_key)
 SELECT id,release_id,topic_id,source_key FROM practice_question;

CREATE TABLE learning_run (
    id uuid PRIMARY KEY,
    profile_id uuid NOT NULL REFERENCES anonymous_profile,
    request_id uuid NOT NULL,
    request_sha256 text NOT NULL,
    release_id bigint NOT NULL REFERENCES bank_release,
    mode text NOT NULL CHECK(mode IN ('practice','exam')),
    category_codes text[] NOT NULL CHECK(cardinality(category_codes)>0),
    selection_filter text NOT NULL CHECK(selection_filter IN ('all','mistakes','new','correct','saved')),
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    UNIQUE(profile_id,request_id), UNIQUE(id,profile_id)
);
CREATE TABLE learning_run_question (
    run_id uuid NOT NULL REFERENCES learning_run,
    position integer NOT NULL CHECK(position>0),
    question_id bigint NOT NULL REFERENCES learning_question_ref,
    PRIMARY KEY(run_id,question_id), UNIQUE(run_id,position)
);
CREATE TABLE learning_attempt (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    profile_id uuid NOT NULL REFERENCES anonymous_profile,
    attempt_id uuid NOT NULL,
    run_id uuid NOT NULL,
    question_id bigint NOT NULL REFERENCES learning_question_ref,
    selected_ordinal smallint NOT NULL CHECK(selected_ordinal BETWEEN 1 AND 5),
    correct_ordinal smallint NOT NULL CHECK(correct_ordinal BETWEEN 1 AND 5),
    is_correct boolean GENERATED ALWAYS AS(selected_ordinal=correct_ordinal) STORED,
    elapsed_ms integer CHECK(elapsed_ms BETWEEN 0 AND 86400000),
    answered_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY(run_id,profile_id) REFERENCES learning_run(id,profile_id),
    FOREIGN KEY(run_id,question_id) REFERENCES learning_run_question(run_id,question_id),
    UNIQUE(profile_id,attempt_id), UNIQUE(run_id,question_id)
);
CREATE INDEX learning_attempt_latest ON learning_attempt(profile_id,question_id,answered_at DESC,id DESC);
CREATE INDEX learning_attempt_history ON learning_attempt(profile_id,answered_at DESC,id DESC);
CREATE TABLE learning_bookmark (
    profile_id uuid NOT NULL REFERENCES anonymous_profile,
    question_id bigint NOT NULL REFERENCES learning_question_ref,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(profile_id,question_id)
);
CREATE INDEX learning_profile_runs ON learning_run(profile_id,started_at DESC);
COMMIT;
