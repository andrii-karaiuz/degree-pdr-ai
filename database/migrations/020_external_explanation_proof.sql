BEGIN;
-- CHECK must reject NULL proof fields rather than accepting SQL UNKNOWN.
ALTER TABLE question_explanation DROP CONSTRAINT external_publication_evidence;
ALTER TABLE question_explanation ADD CONSTRAINT external_publication_evidence CHECK(review_status<>'verified' OR
 (length(trim(explanation_text))>30 AND coalesce(length(trim(source_title)),0)>5 AND
 source_url IS NOT NULL AND coalesce(length(trim(source_section)),0)>0 AND
 source_checked_at IS NOT NULL AND reviewed_at IS NOT NULL AND
 coalesce(evidence->>'source_sha256','') ~ '^[0-9a-f]{64}$' AND
 coalesce(evidence->>'explanation_sha256','') ~ '^[0-9a-f]{64}$' AND
 coalesce(evidence->>'public_sha256','') ~ '^[0-9a-f]{64}$' AND
 coalesce(evidence->>'method','')='content_review' AND
 (NOT expert_required OR coalesce(length(trim(expert_reviewed_by)),0)>0)));
COMMIT;
