BEGIN;

ALTER TABLE learning_interaction
    ADD COLUMN telemetry_version smallint CHECK(telemetry_version=2),
    ADD COLUMN learning_stage text CHECK(learning_stage='completed_review'),
    ADD CONSTRAINT completed_review_media_only CHECK(learning_stage IS NULL OR (
        telemetry_version IS NOT NULL AND wall_ms IS NULL AND hovers IS NULL
        AND (kind IN ('explanation','image') OR kind='sample' AND (explanation_ms IS NOT NULL OR image_ms IS NOT NULL))));

CREATE TABLE pilot_web_telemetry_release (
    version smallint PRIMARY KEY CHECK(version=2),
    frontend_build text NOT NULL,
    deployment_id text NOT NULL,
    azure_completed_at timestamptz NOT NULL,
    public_verified_at timestamptz NOT NULL
);

COMMIT;
