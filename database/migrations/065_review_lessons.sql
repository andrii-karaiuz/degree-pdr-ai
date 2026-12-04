BEGIN;

CREATE TABLE review_lesson (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES learner_account,
    section_number integer NOT NULL,
    section_title text NOT NULL,
    study_day date NOT NULL,
    completed_at timestamptz,
    UNIQUE(account_id,section_number,study_day)
);
CREATE UNIQUE INDEX review_one_open_lesson ON review_lesson(account_id,section_number)
    WHERE completed_at IS NULL;

ALTER TABLE review_plan
    ADD COLUMN lesson_id uuid REFERENCES review_lesson ON DELETE CASCADE,
    ADD COLUMN lesson_position smallint,
    ADD COLUMN unresolved_at_completion boolean,
    ADD CHECK ((lesson_id IS NULL AND lesson_position IS NULL) OR
               (lesson_id IS NOT NULL AND lesson_position IS NOT NULL AND lesson_position>=0)),
    ADD UNIQUE(lesson_id,lesson_position);

CREATE OR REPLACE FUNCTION clear_deleted_review() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM review_lesson WHERE account_id=NEW.id;
    DELETE FROM review_plan WHERE account_id=NEW.id;
    DELETE FROM review_schedule WHERE account_id=NEW.id;
    DELETE FROM review_theory_seen WHERE account_id=NEW.id;
    RETURN NEW;
END;
$$;

COMMIT;
