BEGIN;
-- Existing runs retain the previous, ordered selection mechanism.
-- No questions, answers, categories or historical attempts are rewritten.
ALTER TABLE learning_run ADD COLUMN run_type text NOT NULL DEFAULT 'standard'
    CHECK(run_type IN ('standard','random'));
ALTER TABLE learning_run ADD CONSTRAINT learning_run_random_practice
    CHECK(run_type<>'random' OR mode='practice');
COMMIT;
