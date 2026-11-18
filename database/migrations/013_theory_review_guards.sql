BEGIN;
ALTER TABLE lecture_rule_candidate ADD CONSTRAINT candidate_review_requires_note
 CHECK(status='needs_review' OR (reviewed_at IS NOT NULL AND reviewer_note IS NOT NULL AND length(trim(reviewer_note))>0));
CREATE FUNCTION validate_theory_segment() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE duration integer;
BEGIN
 SELECT duration_seconds INTO duration FROM video_lecture WHERE id=NEW.video_id;
 IF duration IS NOT NULL AND (NEW.start_seconds>=duration OR NEW.end_seconds>duration) THEN
   RAISE EXCEPTION 'Segment outside lecture duration';
 END IF;
 IF NEW.review_status='verified' AND (coalesce(NEW.evidence->>'method','')<>'manual'
    OR coalesce(length(trim(NEW.evidence->>'note')),0)=0) THEN
   RAISE EXCEPTION 'Verified timestamps require manual confirmation evidence';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER valid_theory_segment BEFORE INSERT OR UPDATE ON video_segment
 FOR EACH ROW EXECUTE FUNCTION validate_theory_segment();
CREATE FUNCTION validate_candidate_publication() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.published_segment_id IS NOT NULL AND NOT EXISTS (
   SELECT 1 FROM video_segment s JOIN regulation_video_segment m ON m.segment_id=s.id
   JOIN lecture_transcript_chunk c ON c.id=NEW.chunk_id
   JOIN lecture_transcription t ON t.id=c.transcription_id
   WHERE s.id=NEW.published_segment_id AND s.review_status='verified'
    AND s.video_id=t.video_id AND m.block_id=NEW.block_id
 ) THEN RAISE EXCEPTION 'Candidate publication must match its manually verified video and rule'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER valid_candidate_publication BEFORE INSERT OR UPDATE ON lecture_rule_candidate
 FOR EACH ROW EXECUTE FUNCTION validate_candidate_publication();
CREATE FUNCTION reject_regulation_edit() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Normative content is immutable; import a reviewed new revision'; END $$;
CREATE TRIGGER immutable_regulation_block BEFORE UPDATE OR DELETE ON regulation_block
 FOR EACH ROW EXECUTE FUNCTION reject_regulation_edit();
CREATE TRIGGER immutable_regulation_section BEFORE UPDATE OR DELETE ON regulation_section
 FOR EACH ROW EXECUTE FUNCTION reject_regulation_edit();
CREATE TRIGGER immutable_regulation_group BEFORE UPDATE OR DELETE ON regulation_group
 FOR EACH ROW EXECUTE FUNCTION reject_regulation_edit();
COMMIT;
