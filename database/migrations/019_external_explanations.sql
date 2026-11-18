BEGIN;
-- Supplement the owned-run explanation API; normative mappings remain unchanged.
CREATE TABLE question_explanation (
 question_id bigint PRIMARY KEY REFERENCES learning_question_ref,
 explanation_type text NOT NULL CHECK(explanation_type IN ('pdr_rule','medical','technical','driving_safety','legal','other')),
 content_group text NOT NULL CHECK(length(trim(content_group))>0),
 explanation_text text NOT NULL DEFAULT '',
 source_title text,
 source_url text CHECK(source_url IS NULL OR source_url ~ '^https://[^[:space:]]+$'),
 source_section text,
 source_date date,
 source_checked_at timestamptz,
 review_status text NOT NULL CHECK(review_status IN ('verified','candidate','source_conflict','no_source')),
 review_notes text NOT NULL CHECK(length(trim(review_notes))>20),
 question_sha256 text NOT NULL CHECK(question_sha256 ~ '^[0-9a-f]{64}$'),
 evidence jsonb NOT NULL CHECK(jsonb_typeof(evidence)='object'),
 expert_required boolean NOT NULL DEFAULT false,
 expert_reviewed_by text,
 reviewed_by text NOT NULL CHECK(length(trim(reviewed_by))>0),
 reviewed_at timestamptz,
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CONSTRAINT external_publication_evidence CHECK(review_status<>'verified' OR
  (length(trim(explanation_text))>30 AND length(trim(source_title))>5 AND
   source_url IS NOT NULL AND length(trim(source_section))>0 AND
   source_checked_at IS NOT NULL AND reviewed_at IS NOT NULL AND
   evidence ? 'source_sha256' AND evidence ? 'explanation_sha256' AND
   evidence->>'method'='content_review' AND
   (NOT expert_required OR length(trim(expert_reviewed_by))>0))),
 CONSTRAINT medical_expert_required CHECK(explanation_type<>'medical' OR expert_required)
);
CREATE INDEX question_explanation_public ON question_explanation(question_id) WHERE review_status='verified';
COMMIT;
