BEGIN;
-- The existing question-to-rule relation also supports unpublished video work.
-- Extend it without promoting any old evidence to normative confirmation.
ALTER TABLE regulation_question DROP CONSTRAINT regulation_question_review_status_check;
ALTER TABLE regulation_question ADD CONSTRAINT regulation_question_review_status_check CHECK(review_status IN ('needs_review','candidate','verified'));
ALTER TABLE regulation_question ADD COLUMN revision_id bigint REFERENCES regulation_revision,
 ADD COLUMN priority integer NOT NULL DEFAULT 1 CHECK(priority>0),
 ADD COLUMN application_text text NOT NULL DEFAULT '',
 ADD COLUMN question_sha256 text CHECK(question_sha256 ~ '^[0-9a-f]{64}$'),
 ADD COLUMN block_sha256 text CHECK(block_sha256 ~ '^[0-9a-f]{64}$'),
 ADD COLUMN source_url text,
 ADD COLUMN reviewed_at timestamptz;
ALTER TABLE regulation_question ADD CONSTRAINT question_rule_revision FOREIGN KEY(block_id,revision_id) REFERENCES regulation_block(id,revision_id);
CREATE TABLE question_rule_review (
 question_id bigint NOT NULL REFERENCES learning_question_ref,
 revision_id bigint NOT NULL REFERENCES regulation_revision,
 status text NOT NULL CHECK(status IN ('verified','candidate','no_direct_rule')),
 source_url text NOT NULL CHECK(length(source_url)>0),
 rationale text NOT NULL CHECK(length(trim(rationale))>20),
 question_sha256 text NOT NULL CHECK(question_sha256 ~ '^[0-9a-f]{64}$'),
 evidence jsonb NOT NULL CHECK(jsonb_typeof(evidence)='object'),
 reviewed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(question_id,revision_id)
);
CREATE INDEX question_rule_public ON regulation_question(question_id,revision_id,priority) WHERE review_status='verified';
COMMIT;
