BEGIN;
-- A theory approval is not a grant for answer explanations.
CREATE TABLE explanation_artwork_permission (
 illustration_id bigint PRIMARY KEY REFERENCES regulation_illustration(id),
 allowed boolean NOT NULL DEFAULT false,
 usage_scope text NOT NULL CHECK(usage_scope='test_explanations'),
 illustration_sha256 text NOT NULL CHECK(illustration_sha256 ~ '^[0-9a-f]{64}$'),
 evidence text NOT NULL CHECK(length(trim(evidence))>25),
 confirmed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE explanation_illustration (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 question_id bigint NOT NULL REFERENCES learning_question_ref,
 revision_id bigint NOT NULL REFERENCES regulation_revision(id),
 block_id bigint NOT NULL REFERENCES regulation_block(id),
 illustration_id bigint NOT NULL REFERENCES regulation_illustration(id),
 question_sha256 text NOT NULL CHECK(question_sha256 ~ '^[0-9a-f]{64}$'),
 review_sha256 text NOT NULL CHECK(review_sha256 ~ '^[0-9a-f]{64}$'),
 block_sha256 text NOT NULL CHECK(block_sha256 ~ '^[0-9a-f]{64}$'),
 application_sha256 text NOT NULL CHECK(application_sha256 ~ '^[0-9a-f]{64}$'),
 illustration_sha256 text NOT NULL CHECK(illustration_sha256 ~ '^[0-9a-f]{64}$'),
 caption text NOT NULL CHECK(length(trim(caption))>5),
 rationale text NOT NULL CHECK(length(trim(rationale))>30),
 review_status text NOT NULL DEFAULT 'candidate' CHECK(review_status IN ('candidate','verified')),
 stage text NOT NULL CHECK(stage IN ('pilot','expanded')),
 position integer NOT NULL CHECK(position BETWEEN 1 AND 3),
 reviewed_by text NOT NULL CHECK(length(trim(reviewed_by))>5),
 reviewed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(question_id,illustration_id),
 FOREIGN KEY(block_id,revision_id) REFERENCES regulation_block(id,revision_id)
);
CREATE INDEX explanation_illustration_public ON explanation_illustration(question_id,revision_id,position) WHERE review_status='verified';
CREATE FUNCTION validate_explanation_illustration() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM regulation_illustration i
   JOIN regulation_question q ON q.block_id=i.block_id AND q.revision_id=i.revision_id
   JOIN question_rule_review r ON r.question_id=q.question_id AND r.revision_id=q.revision_id
   WHERE i.id=NEW.illustration_id AND i.block_id=NEW.block_id AND i.revision_id=NEW.revision_id
     AND q.question_id=NEW.question_id AND q.review_status='verified' AND r.status='verified'
     AND q.question_sha256=NEW.question_sha256 AND r.question_sha256=NEW.question_sha256
     AND q.block_sha256=NEW.block_sha256 AND i.body_sha256=NEW.block_sha256
     AND i.sha256=NEW.illustration_sha256 AND i.status='approved') THEN
   RAISE EXCEPTION 'Explanation artwork must bind an already verified question to its exact approved normative illustration';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER explanation_illustration_guard BEFORE INSERT OR UPDATE ON explanation_illustration
 FOR EACH ROW EXECUTE FUNCTION validate_explanation_illustration();
COMMIT;
