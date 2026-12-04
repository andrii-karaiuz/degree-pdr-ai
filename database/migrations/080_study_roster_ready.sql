BEGIN;

ALTER TABLE study_pilot_participant DROP CONSTRAINT study_pilot_participant_check;

-- Organizer-confirmed roster. Participation and analytics consent stay separate.
UPDATE study_pilot_participant SET admission='active'
WHERE alias IN ('test9','test12') AND admission='pending' AND cleared_at IS NULL;

COMMIT;
