BEGIN;

ALTER TABLE study_pilot_run ADD COLUMN protocol_version text NOT NULL DEFAULT 'pilot-18-v1';
ALTER TABLE study_pilot_run ADD CHECK (
    protocol_version = 'pilot-18-v1' OR (protocol_version = 'pilot-18-v2' AND phase IN ('baseline','review'))
);
DROP INDEX study_pilot_one_assessment;
CREATE UNIQUE INDEX study_pilot_one_assessment
    ON study_pilot_run(account_id,topic_code,phase,protocol_version) WHERE phase<>'review';

ALTER TABLE review_lesson ADD COLUMN research_protocol text;
ALTER TABLE review_lesson DROP CONSTRAINT review_lesson_account_id_section_number_study_day_key;
CREATE UNIQUE INDEX review_lesson_day_scope
    ON review_lesson(account_id,section_number,study_day,coalesce(research_protocol,''));
DROP INDEX review_one_open_lesson;
CREATE UNIQUE INDEX review_one_open_lesson
    ON review_lesson(account_id,section_number,coalesce(research_protocol,''))
    WHERE completed_at IS NULL;

CREATE TABLE study_pilot_full_review (
    account_id uuid NOT NULL,
    topic_code text NOT NULL,
    lesson_id uuid NOT NULL UNIQUE REFERENCES review_lesson,
    actual char(1) NOT NULL CHECK (actual IN ('A','B','C')),
    reason text,
    PRIMARY KEY (account_id,topic_code),
    FOREIGN KEY (account_id,topic_code) REFERENCES study_pilot_assignment
);

CREATE VIEW study_pilot_lesson_link AS
    SELECT lesson_id, 'pilot-18-v1'::text AS protocol_version FROM study_pilot_assignment WHERE lesson_id IS NOT NULL
    UNION ALL SELECT lesson_id, 'pilot-18-v2' FROM study_pilot_full_review;

COMMIT;
