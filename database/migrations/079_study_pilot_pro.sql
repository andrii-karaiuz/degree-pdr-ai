BEGIN;

ALTER TABLE study_pilot_participant
    ADD COLUMN pro_granted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ADD COLUMN pro_revoked_at timestamptz,
    ADD COLUMN clearance_reference text,
    ADD COLUMN cleared_by uuid REFERENCES learner_account;

CREATE TABLE study_pilot_participation_event (
    account_id uuid NOT NULL REFERENCES study_pilot_participant,
    version text NOT NULL,
    recorded_at timestamptz NOT NULL,
    granted boolean NOT NULL,
    PRIMARY KEY(account_id,version,granted)
);
INSERT INTO study_pilot_participation_event
SELECT account_id,participation_version,accepted_at,true FROM study_pilot_participant WHERE accepted_at IS NOT NULL;
INSERT INTO study_pilot_participation_event
SELECT account_id,participation_version,withdrawn_at,false FROM study_pilot_participant
WHERE accepted_at IS NOT NULL AND withdrawn_at IS NOT NULL;

COMMIT;
