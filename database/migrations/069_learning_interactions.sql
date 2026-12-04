BEGIN;

ALTER TABLE learning_run
    ADD COLUMN study_source text CHECK(study_source IN ('topic','random','search','mistakes','saved','difficult','author')),
    ADD COLUMN study_topic_id bigint REFERENCES topic;
CREATE INDEX learning_run_open_practice ON learning_run(profile_id,started_at DESC)
    WHERE mode='practice' AND finished_at IS NULL AND study_source IS NOT NULL;

CREATE TABLE learning_interaction (
    account_id uuid NOT NULL REFERENCES learner_account,
    event_id uuid NOT NULL,
    run_id uuid NOT NULL,
    question_id bigint NOT NULL,
    destination_id bigint,
    version smallint NOT NULL CHECK(version=1),
    policy_version text NOT NULL,
    observed_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    kind text NOT NULL CHECK(kind IN ('view','move','sample','explanation','image','leave','theory')),
    mouse_supported boolean,
    wall_ms integer CHECK(wall_ms BETWEEN 0 AND 20000),
    active_ms integer CHECK(active_ms BETWEEN 0 AND wall_ms),
    explanation_ms integer CHECK(explanation_ms BETWEEN 0 AND 20000),
    image_ms integer CHECK(image_ms BETWEEN 0 AND 20000),
    hover_ms integer CHECK(hover_ms BETWEEN 0 AND 20000),
    hovers integer CHECK(hovers BETWEEN 0 AND 1000),
    switches integer CHECK(switches BETWEEN 0 AND hovers),
    hover_returns integer CHECK(hover_returns BETWEEN 0 AND hovers),
    PRIMARY KEY(account_id,event_id),
    FOREIGN KEY(run_id,account_id) REFERENCES learning_run(id,profile_id) ON DELETE CASCADE,
    FOREIGN KEY(run_id,question_id) REFERENCES learning_run_question(run_id,question_id) ON DELETE CASCADE,
    FOREIGN KEY(run_id,destination_id) REFERENCES learning_run_question(run_id,question_id) ON DELETE CASCADE,
    CHECK((kind='move')=(destination_id IS NOT NULL)),
    CHECK((kind='sample')=(wall_ms IS NOT NULL OR explanation_ms IS NOT NULL OR image_ms IS NOT NULL OR hovers IS NOT NULL)),
    CHECK((wall_ms IS NULL)=(active_ms IS NULL)),
    CHECK((hovers IS NULL)=(switches IS NULL) AND (hovers IS NULL)=(hover_returns IS NULL) AND
          (hovers IS NULL)=(hover_ms IS NULL)),
    CHECK((kind='view')=(mouse_supported IS NOT NULL))
);
CREATE INDEX learning_interaction_run_question ON learning_interaction(run_id,question_id,observed_at);
CREATE INDEX learning_interaction_expiry ON learning_interaction(expires_at);

CREATE TABLE learning_research_consent (
    account_id uuid PRIMARY KEY REFERENCES learner_account,
    version text NOT NULL,
    granted_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE FUNCTION clear_deleted_learning_interactions() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM learning_interaction WHERE account_id=NEW.id;
    DELETE FROM learning_research_consent WHERE account_id=NEW.id;
    RETURN NEW;
END;
$$;
CREATE TRIGGER clear_deleted_learning_interactions AFTER UPDATE OF deleted_at ON learner_account
    FOR EACH ROW WHEN (OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL)
    EXECUTE FUNCTION clear_deleted_learning_interactions();

COMMIT;
