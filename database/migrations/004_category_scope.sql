BEGIN;
-- Category evidence is additive: immutable exam content and review decisions
-- are deliberately not rewritten. Missing evidence never implies "common".
CREATE TABLE topic_category_scope (
    topic_id bigint PRIMARY KEY REFERENCES topic,
    scope text NOT NULL CHECK (scope IN ('common','specific','needs_review')),
    source_document_id bigint NOT NULL REFERENCES source_document,
    source_page integer NOT NULL CHECK (source_page > 0),
    source_heading text NOT NULL CHECK (length(trim(source_heading)) > 0),
    evidence jsonb NOT NULL CHECK (jsonb_typeof(evidence)='object'),
    verified_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX question_category_lookup ON question_category(category_code,question_id);

CREATE FUNCTION question_matches_categories(qid bigint, codes text[]) RETURNS boolean
LANGUAGE sql STABLE PARALLEL SAFE AS $$
  SELECT EXISTS (
    SELECT 1 FROM question q JOIN topic_category_scope s ON s.topic_id=q.topic_id
    JOIN source_document d ON d.id=s.source_document_id AND d.release_id=q.release_id AND d.kind='questions'
    WHERE q.id=qid AND (
      s.scope='common' OR (s.scope='specific' AND EXISTS (
        SELECT 1 FROM question_category c
        WHERE c.question_id=q.id AND c.category_code=ANY(codes)
      ))
    )
  )
$$;
COMMIT;
