BEGIN;
-- Existing unconsumed challenges cannot authorize any of the new scoped actions.
-- No personal history, preference, bank or regulation data is changed here.
ALTER TABLE progress_clear_challenge ADD COLUMN scope text NOT NULL DEFAULT 'legacy'
 CHECK(scope IN ('legacy','tests','bookmarks','exams','all'));
COMMIT;
