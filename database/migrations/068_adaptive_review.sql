BEGIN;

ALTER TABLE review_lesson
    ADD COLUMN algorithm_version text NOT NULL DEFAULT 'analytical-v1',
    ADD COLUMN question_budget bigint[],
    ADD CHECK ((algorithm_version='analytical-v1' AND question_budget IS NULL) OR
               (algorithm_version='adaptive-v1' AND question_budget IS NOT NULL
                AND cardinality(question_budget) BETWEEN 1 AND 20));

ALTER TABLE review_plan
    ADD COLUMN decision jsonb,
    ADD CHECK (decision IS NULL OR (lesson_id IS NOT NULL AND jsonb_typeof(decision)='object')),
    DROP CONSTRAINT review_plan_account_id_study_day_block_id_key;

CREATE UNIQUE INDEX review_one_analytical_plan_per_rule_day
    ON review_plan(account_id,study_day,block_id) WHERE decision IS NULL;

ALTER TABLE review_theory_seen ADD COLUMN last_seen_at timestamptz;

CREATE OR REPLACE FUNCTION remember_review_theory() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO review_theory_seen(account_id,block_id,last_seen_at)
    SELECT a.id,b.block_id,clock_timestamp()
    FROM learner_account a JOIN review_pilot_block b ON b.block_id=NEW.block_id
    WHERE a.id=NEW.profile_id AND a.deleted_at IS NULL
    ON CONFLICT(account_id,block_id) DO UPDATE SET last_seen_at=excluded.last_seen_at;
    RETURN NEW;
END;
$$;

COMMIT;
