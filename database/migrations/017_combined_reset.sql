BEGIN;
ALTER TABLE progress_clear_challenge DROP CONSTRAINT progress_clear_challenge_scope_check;
ALTER TABLE progress_clear_challenge ADD CONSTRAINT progress_clear_challenge_scope_check CHECK(scope IN
 ('legacy','tests','bookmarks','exams','all','tests+bookmarks','tests+exams','bookmarks+exams','tests+bookmarks+exams'));
COMMIT;
