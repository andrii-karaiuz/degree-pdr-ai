BEGIN;
-- Full source coverage lives here even when the immutable question tables
-- cannot yet accept a record. A confirmed answer alone never activates it.
CREATE FUNCTION bank_checks_ready(checks jsonb) RETURNS boolean
LANGUAGE sql IMMUTABLE STRICT AS $$
 SELECT bool_and(coalesce(
   checks->component->>'automatic' = 'passed' AND
   checks->component->>'review' = 'verified', false))
 FROM unnest(ARRAY['answer','text','options','category','images']) AS component
$$;

CREATE TABLE bank_record_review (
    release_id bigint NOT NULL REFERENCES bank_release,
    source_key text NOT NULL,
    source_fingerprint text NOT NULL CHECK(source_fingerprint ~ '^[0-9a-f]{64}$'),
    payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='object'),
    verification jsonb NOT NULL CHECK(jsonb_typeof(verification)='object'),
    question_id bigint,
    ready_for_use boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(release_id,source_key),
    FOREIGN KEY(question_id,release_id) REFERENCES question(id,release_id),
    CHECK(coalesce(payload->>'source_key'=source_key,false)),
    CHECK(NOT ready_for_use OR (
        source_key NOT IN ('53:39','54:24') AND
        question_id IS NOT NULL AND
        coalesce(payload->>'status'='confirmed',false) AND
        bank_checks_ready(verification)))
);

CREATE FUNCTION check_bank_review_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.question_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM question q WHERE q.id=NEW.question_id
        AND q.release_id=NEW.release_id AND q.source_key=NEW.source_key) THEN
        RAISE EXCEPTION 'Review refers to a different source question';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER bank_review_identity BEFORE INSERT OR UPDATE ON bank_record_review
 FOR EACH ROW EXECUTE FUNCTION check_bank_review_identity();

CREATE TABLE bank_ingest_run (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    release_id bigint NOT NULL REFERENCES bank_release,
    bundle_sha256 text NOT NULL CHECK(bundle_sha256 ~ '^[0-9a-f]{64}$'),
    counts jsonb NOT NULL,
    imported_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(release_id,bundle_sha256)
);

CREATE VIEW active_question AS
 SELECT q.* FROM question q JOIN bank_record_review r
 ON r.question_id=q.id AND r.release_id=q.release_id AND r.source_key=q.source_key
 WHERE r.ready_for_use AND bank_checks_ready(r.verification)
 AND r.payload->>'status'='confirmed';

CREATE FUNCTION require_active_session_question() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM active_question q
                   WHERE q.id=NEW.question_id AND q.release_id=NEW.release_id) THEN
        RAISE EXCEPTION 'Question is not approved for active testing';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER active_session_question BEFORE INSERT OR UPDATE ON session_question
 FOR EACH ROW EXECUTE FUNCTION require_active_session_question();
COMMIT;
