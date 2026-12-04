BEGIN;

CREATE TABLE pilot_web_review_release (
    version smallint PRIMARY KEY CHECK(version=1),
    frontend_build text NOT NULL,
    deployment_id text NOT NULL,
    azure_completed_at timestamptz NOT NULL,
    public_verified_at timestamptz NOT NULL,
    CHECK (public_verified_at >= azure_completed_at)
);

CREATE TABLE pilot_web_review_presentation (
    lesson_id uuid PRIMARY KEY REFERENCES review_lesson(id) ON DELETE CASCADE,
    existed_at_migration boolean NOT NULL DEFAULT false,
    first_normative_context_at timestamptz,
    first_compact_navigation_at timestamptz
);

INSERT INTO pilot_web_review_presentation(lesson_id,existed_at_migration)
SELECT lesson_id,true FROM study_pilot_full_review WHERE protocol_version='pilot-18-v3';

COMMIT;
