BEGIN;
-- A separate, explicit practice admission does not rewrite source evidence,
-- immutable official questions/options, or the existing official-ready view.
CREATE TABLE external_practice_admission (
    id bigint PRIMARY KEY DEFAULT nextval(pg_get_serial_sequence('question','id')::regclass),
    release_id bigint NOT NULL,
    source_key text NOT NULL CHECK(source_key IN ('53:39','54:24')),
    topic_id bigint NOT NULL,
    source_fingerprint text NOT NULL CHECK(source_fingerprint ~ '^[0-9a-f]{64}$'),
    correct_ordinal smallint NOT NULL,
    approval_note text NOT NULL CHECK(length(trim(approval_note))>0),
    admitted_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY(release_id,source_key) REFERENCES bank_record_review(release_id,source_key),
    FOREIGN KEY(topic_id,release_id) REFERENCES topic(id,release_id),
    UNIQUE(release_id,source_key),
    CHECK((source_key='53:39' AND correct_ordinal=4) OR (source_key='54:24' AND correct_ordinal=1))
);

CREATE VIEW admitted_external_practice AS
 SELECT e.*,r.payload FROM external_practice_admission e JOIN bank_record_review r
 ON r.release_id=e.release_id AND r.source_key=e.source_key AND r.source_fingerprint=e.source_fingerprint
 JOIN topic t ON t.id=e.topic_id AND t.release_id=e.release_id AND t.code=r.payload->>'topic_code'
 WHERE r.payload->>'status'='confirmed_external'
 AND r.verification->'answer'->>'review'='verified_external'
 AND (r.payload->>'correct_ordinal')::integer=e.correct_ordinal
 AND r.payload->'answer_evidence'->>'official_key_2025_verified'='false'
 AND r.verification->'text'->>'automatic'='passed'
 AND r.verification->'options'->>'automatic'='passed'
 AND r.verification->'images'->>'automatic'='passed';

CREATE VIEW practice_question AS
 SELECT q.* FROM active_question q
 UNION ALL
 SELECT e.id,e.release_id,e.topic_id,e.source_key,e.payload->>'body',
   ARRAY(SELECT jsonb_array_elements_text(e.payload->'source_pages')::integer),
   e.payload->>'content_sha256',(e.payload->>'reviewed_at')::timestamptz
 FROM admitted_external_practice e;

CREATE VIEW practice_answer_option AS
 SELECT question_id,ordinal,body,is_correct,answer_source_page FROM answer_option
 UNION ALL
 SELECT e.id,(o->>'ordinal')::smallint,o->>'body',(o->>'ordinal')::integer=e.correct_ordinal,NULL::integer
 FROM admitted_external_practice e CROSS JOIN LATERAL jsonb_array_elements(e.payload->'options') o;

CREATE VIEW practice_question_category AS
 SELECT question_id,category_code FROM question_category
 UNION ALL
 SELECT e.id,c.code FROM admitted_external_practice e
 JOIN topic_category_scope s ON s.topic_id=e.topic_id AND s.scope='specific'
 CROSS JOIN LATERAL jsonb_array_elements_text(s.evidence->'categories') c(code)
 JOIN vehicle_category v ON v.code=c.code;

CREATE OR REPLACE FUNCTION question_matches_categories(qid bigint, codes text[]) RETURNS boolean
LANGUAGE sql STABLE PARALLEL SAFE AS $$
 SELECT EXISTS (
   SELECT 1 FROM practice_question q JOIN topic_category_scope s ON s.topic_id=q.topic_id
   JOIN source_document d ON d.id=s.source_document_id AND d.release_id=q.release_id AND d.kind='questions'
   WHERE q.id=qid AND (s.scope='common' OR (s.scope='specific' AND EXISTS (
     SELECT 1 FROM practice_question_category c WHERE c.question_id=q.id AND c.category_code=ANY(codes)
   )))
 )
$$;
COMMIT;
