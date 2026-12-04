BEGIN;

CREATE SEQUENCE learning_bookmark_revision_seq;
CREATE TABLE learning_bookmark_revision (
    profile_id uuid NOT NULL REFERENCES anonymous_profile ON DELETE CASCADE,
    question_id bigint NOT NULL REFERENCES learning_question_ref ON DELETE CASCADE,
    revision bigint NOT NULL DEFAULT nextval('learning_bookmark_revision_seq'),
    PRIMARY KEY (profile_id, question_id)
);
ALTER SEQUENCE learning_bookmark_revision_seq OWNED BY learning_bookmark_revision.revision;

INSERT INTO learning_bookmark_revision (profile_id, question_id)
SELECT profile_id, question_id FROM learning_bookmark;

CREATE FUNCTION advance_learning_bookmark_revision() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        INSERT INTO learning_bookmark_revision(profile_id, question_id)
        VALUES (OLD.profile_id, OLD.question_id)
        ON CONFLICT (profile_id, question_id) DO UPDATE SET revision=EXCLUDED.revision;
        RETURN OLD;
    END IF;
    INSERT INTO learning_bookmark_revision(profile_id, question_id)
    VALUES (NEW.profile_id, NEW.question_id)
    ON CONFLICT (profile_id, question_id) DO UPDATE SET revision=EXCLUDED.revision;
    RETURN NEW;
END;
$$;

CREATE TRIGGER learning_bookmark_revision_on_change
AFTER INSERT OR DELETE ON learning_bookmark
FOR EACH ROW EXECUTE FUNCTION advance_learning_bookmark_revision();

COMMIT;
