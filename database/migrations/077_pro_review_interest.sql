BEGIN;

ALTER TABLE pro_interest_event DROP CONSTRAINT pro_interest_event_check;
ALTER TABLE pro_interest_event ADD CONSTRAINT pro_interest_event_feature_source_check
    CHECK ((feature_key = 'explanations' AND source_screen IN ('quiz','exam_review','practice_review'))
        OR (feature_key = 'video' AND source_screen IN ('theory_home','video_link'))
        OR (feature_key = 'ai_review' AND source_screen IN ('tests_home','theory_section','review_link')));

COMMIT;
