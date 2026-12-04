BEGIN;

ALTER TABLE study_pilot_participant ADD COLUMN offline_revoked_at timestamptz;

COMMIT;
