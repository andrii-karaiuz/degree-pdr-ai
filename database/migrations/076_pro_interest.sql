BEGIN;

CREATE TABLE pro_interest_event (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES learner_account ON DELETE CASCADE,
    session_id uuid NOT NULL,
    feature_key text NOT NULL,
    source_screen text NOT NULL,
    clicked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    modal_shown_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    buy_clicked_at timestamptz,
    contact_opened_at timestamptz,
    dismissed_at timestamptz,
    CHECK ((feature_key = 'explanations' AND source_screen IN ('quiz','exam_review','practice_review'))
        OR (feature_key = 'video' AND source_screen IN ('theory_home','video_link')))
);
CREATE INDEX pro_interest_account_time ON pro_interest_event(account_id,clicked_at DESC);

CREATE TABLE pro_interest_offer (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES learner_account ON DELETE CASCADE,
    placement text NOT NULL CHECK (placement IN ('locked_modal','tests_home','cabinet')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    shown_at timestamptz
);
CREATE INDEX pro_offer_account_time ON pro_interest_offer(account_id,created_at DESC);

COMMIT;
