BEGIN;

-- Existing lessons keep the same block IDs and intervals. New stages can
-- reference a verified regulation directly or consist solely of questions.
ALTER TABLE review_plan
    ALTER COLUMN block_id DROP NOT NULL,
    DROP CONSTRAINT review_plan_block_id_fkey,
    ADD FOREIGN KEY(block_id) REFERENCES regulation_block,
    ADD CHECK(block_id IS NOT NULL OR (lesson_id IS NOT NULL AND decision IS NOT NULL));

ALTER TABLE review_lesson DROP CONSTRAINT review_lesson_check;
ALTER TABLE review_lesson ADD CHECK (
    (algorithm_version='analytical-v1' AND question_budget IS NULL) OR
    (algorithm_version='adaptive-v1' AND question_budget IS NOT NULL
        AND cardinality(question_budget) BETWEEN 1 AND 2332)
);

CREATE TABLE review_question_schedule (
    account_id uuid NOT NULL REFERENCES learner_account,
    question_id bigint NOT NULL REFERENCES learning_question_ref,
    attempt_row bigint NOT NULL REFERENCES learning_attempt(id) ON DELETE CASCADE,
    due_on date NOT NULL,
    step smallint NOT NULL CHECK(step BETWEEN -1 AND 4),
    PRIMARY KEY(account_id,question_id)
);

CREATE OR REPLACE FUNCTION clear_deleted_review() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM review_lesson WHERE account_id=NEW.id;
    DELETE FROM review_plan WHERE account_id=NEW.id;
    DELETE FROM review_schedule WHERE account_id=NEW.id;
    DELETE FROM review_theory_seen WHERE account_id=NEW.id;
    DELETE FROM review_question_schedule WHERE account_id=NEW.id;
    RETURN NEW;
END;
$$;

COMMIT;
