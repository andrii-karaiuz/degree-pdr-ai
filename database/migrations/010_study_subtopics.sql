BEGIN;
-- Additive learning taxonomy. The immutable source topic/question and all
-- historical foreign keys remain intact; exams still use source topics.
CREATE TABLE study_subtopic (
    topic_id bigint PRIMARY KEY,
    parent_topic_id bigint NOT NULL,
    release_id bigint NOT NULL,
    needs_review boolean NOT NULL DEFAULT false,
    FOREIGN KEY(topic_id,release_id) REFERENCES topic(id,release_id),
    FOREIGN KEY(parent_topic_id,release_id) REFERENCES topic(id,release_id),
    CHECK(topic_id<>parent_topic_id),
    UNIQUE(topic_id,parent_topic_id,release_id)
);
CREATE TABLE question_study_topic (
    question_id bigint PRIMARY KEY,
    release_id bigint NOT NULL,
    source_topic_id bigint NOT NULL,
    topic_id bigint NOT NULL,
    status text NOT NULL CHECK(status IN ('content_reviewed','needs_review')),
    evidence jsonb NOT NULL CHECK(jsonb_typeof(evidence)='object'),
    reviewed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY(question_id,release_id) REFERENCES question(id,release_id),
    FOREIGN KEY(topic_id,source_topic_id,release_id)
        REFERENCES study_subtopic(topic_id,parent_topic_id,release_id)
);
CREATE INDEX question_study_topic_lookup ON question_study_topic(topic_id,question_id);
CREATE FUNCTION check_study_assignment() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS(SELECT 1 FROM question q JOIN study_subtopic s ON s.topic_id=NEW.topic_id
        WHERE q.id=NEW.question_id AND q.topic_id=NEW.source_topic_id
        AND q.release_id=NEW.release_id AND s.needs_review=(NEW.status='needs_review')) THEN
        RAISE EXCEPTION 'Study assignment does not match the immutable source or review state';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER valid_study_assignment BEFORE INSERT OR UPDATE ON question_study_topic
    FOR EACH ROW EXECUTE FUNCTION check_study_assignment();
COMMIT;
