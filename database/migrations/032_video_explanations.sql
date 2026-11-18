BEGIN;
-- Reuse the original video/point/question relations. ASR drafts stay private.
ALTER TABLE video_segment ADD COLUMN title text NOT NULL DEFAULT '',
 ADD COLUMN summary text NOT NULL DEFAULT '';
ALTER TABLE question_video
 ADD COLUMN review_status text NOT NULL DEFAULT 'candidate'
   CHECK(review_status IN ('candidate','verified','conflict','rejected')),
 ADD COLUMN question_sha256 text CHECK(question_sha256 ~ '^[0-9a-f]{64}$'),
 ADD COLUMN segment_sha256 text CHECK(segment_sha256 ~ '^[0-9a-f]{64}$'),
 ADD COLUMN evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
 ADD COLUMN reviewed_at timestamptz,
 ADD COLUMN reviewer_note text,
 ADD CONSTRAINT verified_question_video_proof CHECK(review_status<>'verified' OR (
   question_sha256 IS NOT NULL AND segment_sha256 IS NOT NULL AND reviewed_at IS NOT NULL
   AND coalesce(length(trim(reviewer_note)),0)>0
   AND coalesce(evidence->>'method','')='manual'
   AND coalesce(evidence->>'video_boundaries_checked','')='true'
   AND coalesce(evidence->>'question_and_all_options_read','')='true'
   AND coalesce(evidence->>'question_images_checked','')='true'));
-- Chapters are navigation through the whole lecture, distinct from short
-- question explanations. Neither kind is published by an ASR job.
CREATE TABLE lecture_chapter (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 video_id bigint NOT NULL REFERENCES video_lecture,
 start_seconds integer NOT NULL CHECK(start_seconds>=0),
 end_seconds integer NOT NULL CHECK(end_seconds>start_seconds),
 title text NOT NULL CHECK(length(trim(title))>0),
 review_status text NOT NULL DEFAULT 'candidate'
   CHECK(review_status IN ('candidate','verified','conflict','rejected')),
 evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
 reviewed_at timestamptz,
 reviewer_note text,
 CHECK(review_status<>'verified' OR (reviewed_at IS NOT NULL
   AND coalesce(length(trim(reviewer_note)),0)>0
   AND coalesce(evidence->>'video_boundaries_checked','')='true')),
 UNIQUE(video_id,start_seconds)
);
CREATE TRIGGER valid_lecture_chapter BEFORE INSERT OR UPDATE ON lecture_chapter
 FOR EACH ROW EXECUTE FUNCTION validate_theory_segment();
COMMIT;
