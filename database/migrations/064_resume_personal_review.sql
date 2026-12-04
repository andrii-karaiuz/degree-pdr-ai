BEGIN;

ALTER TABLE review_plan ADD COLUMN position smallint NOT NULL DEFAULT 0
    CHECK (position>=0 AND position<cardinality(question_ids));

-- The old partial result advanced the due date without changing the step.
CREATE TEMP TABLE legacy_review_schedule ON COMMIT DROP AS
SELECT last.account_id,last.block_id,last.next_day,previous.next_day AS previous_due
FROM (
    SELECT DISTINCT ON (account_id,block_id) account_id,block_id,outcome,next_day
    FROM review_plan WHERE completed_at IS NOT NULL
    ORDER BY account_id,block_id,completed_at DESC,study_day DESC
) last
LEFT JOIN LATERAL (
    SELECT p.next_day FROM review_plan p
    WHERE p.account_id=last.account_id AND p.block_id=last.block_id AND p.outcome IN ('passed','mistakes')
    ORDER BY p.completed_at DESC,p.study_day DESC LIMIT 1
) previous ON true
WHERE last.outcome='incomplete';

UPDATE review_schedule s SET due_on=l.previous_due
FROM legacy_review_schedule l WHERE s.account_id=l.account_id AND s.block_id=l.block_id
    AND s.due_on=l.next_day AND l.previous_due IS NOT NULL;

DELETE FROM review_schedule s USING legacy_review_schedule l
WHERE s.account_id=l.account_id AND s.block_id=l.block_id AND s.due_on=l.next_day AND l.previous_due IS NULL;

UPDATE learning_run r SET finished_at=NULL
FROM review_plan p WHERE p.outcome='incomplete' AND p.run_id=r.id AND p.account_id=r.profile_id;

UPDATE review_plan SET completed_at=NULL,next_day=NULL,outcome=NULL WHERE outcome='incomplete';

ALTER TABLE review_plan DROP CONSTRAINT review_plan_outcome_check,
    ADD CONSTRAINT review_plan_outcome_check CHECK (outcome IN ('passed','mistakes'));

COMMIT;
