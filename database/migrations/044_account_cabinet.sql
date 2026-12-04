BEGIN;
-- Additive profile and privacy settings; learning history and purchases stay intact.
ALTER TABLE learner_account
    ADD COLUMN first_name text NOT NULL DEFAULT '' CHECK (length(first_name)<=80),
    ADD COLUMN last_name text NOT NULL DEFAULT '' CHECK (length(last_name)<=80),
    ADD COLUMN middle_name text NOT NULL DEFAULT '' CHECK (length(middle_name)<=80),
    ADD COLUMN nickname text NOT NULL DEFAULT '' CHECK (length(nickname)<=40),
    ADD COLUMN phone text NOT NULL DEFAULT '' CHECK (length(phone)<=16),
    ADD COLUMN leaderboard_visible boolean NOT NULL DEFAULT true,
    ADD COLUMN is_test boolean NOT NULL DEFAULT false,
    ADD COLUMN deleted_at timestamptz;
-- Classify existing profiles with explicitly test-only activity, never by their email/name.
UPDATE learner_account a SET is_test=true
WHERE EXISTS (SELECT 1 FROM learning_run r WHERE r.profile_id=a.id AND r.analytics_origin='test')
  AND NOT EXISTS (SELECT 1 FROM learning_run r WHERE r.profile_id=a.id AND r.analytics_origin<>'test');
ALTER TABLE account_challenge
    ADD COLUMN registration_first_name text NOT NULL DEFAULT '',
    ADD COLUMN registration_last_name text NOT NULL DEFAULT '';
CREATE INDEX account_public_learners ON learner_account(id)
    WHERE leaderboard_visible AND role='learner' AND NOT is_test AND deleted_at IS NULL;
COMMIT;
