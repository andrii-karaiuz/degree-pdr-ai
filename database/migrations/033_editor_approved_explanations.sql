BEGIN;
-- Editorial approval is deliberately distinct from independent specialist verification.
ALTER TABLE question_explanation DROP CONSTRAINT question_explanation_review_status_check;
ALTER TABLE question_explanation ADD CONSTRAINT question_explanation_review_status_check
 CHECK(review_status IN ('verified','candidate','source_conflict','no_source','editor_approved'));
ALTER TABLE question_explanation ADD CONSTRAINT editor_publication_evidence CHECK(review_status<>'editor_approved' OR (
 length(trim(explanation_text))>100 AND coalesce(length(trim(source_title)),0)>5
 AND source_url IS NOT NULL AND coalesce(length(trim(source_section)),0)>0
 AND reviewed_at IS NOT NULL AND source_checked_at IS NOT NULL
 AND coalesce(evidence->>'explanation_sha256','') ~ '^[0-9a-f]{64}$'
 AND coalesce(evidence->>'public_sha256','') ~ '^[0-9a-f]{64}$'
 AND coalesce(evidence->>'decision_file_sha256','') ~ '^[0-9a-f]{64}$'
 AND coalesce(evidence->>'decision_sha256','') ~ '^[0-9a-f]{64}$'
 AND coalesce(evidence->>'source_bundle_sha256','') ~ '^[0-9a-f]{64}$'
 AND coalesce(evidence->>'method','')='owner_authorized_editorial_approval'
 AND coalesce(evidence->>'approval_kind','') IN ('manual_export','authorized_automatic_no_image')
 AND coalesce(evidence->>'publication_blocked','')='false'
 AND coalesce(evidence->>'independent_expert_review','')='false'
 AND (evidence->>'approval_kind'<>'authorized_automatic_no_image' OR coalesce(evidence->>'has_images','')='false')
));
COMMIT;
