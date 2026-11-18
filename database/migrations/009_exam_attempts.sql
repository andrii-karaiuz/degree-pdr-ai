BEGIN;
-- Separate timed-exam metadata; answers reuse the atomic learning history.
CREATE TABLE exam_attempt (
    run_id uuid PRIMARY KEY REFERENCES learning_run,
    profile_id uuid NOT NULL REFERENCES anonymous_profile,
    category_code text NOT NULL REFERENCES vehicle_category(code),
    deadline_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'active' CHECK(status IN ('active','passed','failed')),
    finish_reason text CHECK(finish_reason IN ('completed','third_error','timeout','voluntary')),
    ended_at timestamptz,
    correct_count smallint NOT NULL DEFAULT 0 CHECK(correct_count BETWEEN 0 AND 20),
    incorrect_count smallint NOT NULL DEFAULT 0 CHECK(incorrect_count BETWEEN 0 AND 20),
    unanswered_count smallint NOT NULL DEFAULT 20 CHECK(unanswered_count BETWEEN 0 AND 20),
    elapsed_seconds integer NOT NULL DEFAULT 0 CHECK(elapsed_seconds BETWEEN 0 AND 1200),
    mapping_version text NOT NULL,
    FOREIGN KEY(run_id,profile_id) REFERENCES learning_run(id,profile_id),
    CHECK(correct_count+incorrect_count+unanswered_count=20),
    CHECK((status='active' AND ended_at IS NULL AND finish_reason IS NULL) OR
          (status<>'active' AND ended_at IS NOT NULL AND finish_reason IS NOT NULL)),
    CHECK(status<>'passed' OR (finish_reason='completed' AND unanswered_count=0 AND incorrect_count<=2))
);
CREATE UNIQUE INDEX exam_one_active_profile ON exam_attempt(profile_id) WHERE status='active';
CREATE INDEX exam_profile_history ON exam_attempt(profile_id,deadline_at DESC);
COMMIT;
