BEGIN;

DELETE FROM account_study_clock WHERE kind='video';
ALTER TABLE account_study_clock DROP COLUMN kind;
ALTER TABLE account_learning_day DROP COLUMN video_ms;

COMMIT;
