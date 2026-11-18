BEGIN;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
-- Explicit Ukrainian case folding works even on this cluster's C locale.
CREATE FUNCTION pdr_search_fold(value text) RETURNS text LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
 SELECT trim(regexp_replace(lower(translate(
   replace(replace(replace(replace(normalize(value,NFC),chr(173),''),'’',chr(39)),'ʼ',chr(39)),'‘',chr(39)),
   'АБВГҐДЕЄЖЗИІЇЙКЛМНОПРСТУФХЦЧШЩЬЮЯ','абвгґдеєжзиіїйклмнопрстуфхцчшщьюя')), '[[:space:]]+', ' ', 'g'));
$$;
-- Derived search projection only; source questions/options are never updated.
CREATE MATERIALIZED VIEW question_search_document AS
 SELECT q.id AS question_id,q.release_id,q.source_key,
 split_part(q.source_key,':',2)::integer AS question_number,
 pdr_search_fold(q.body) AS body_folded,
 coalesce((SELECT string_agg(pdr_search_fold(o.body),chr(30) ORDER BY o.ordinal)
   FROM practice_answer_option o WHERE o.question_id=q.id),'') AS options_folded,
 ARRAY(SELECT pdr_search_fold(o.body) FROM practice_answer_option o WHERE o.question_id=q.id ORDER BY o.ordinal) AS option_texts
 FROM practice_question q;
CREATE UNIQUE INDEX question_search_identity ON question_search_document(question_id);
CREATE INDEX question_search_source ON question_search_document(source_key);
CREATE INDEX question_search_number ON question_search_document(question_number);
CREATE INDEX question_search_body ON question_search_document USING gin(body_folded gin_trgm_ops);
CREATE INDEX question_search_options ON question_search_document USING gin(options_folded gin_trgm_ops);
ALTER TABLE learning_run DROP CONSTRAINT learning_run_run_type_check;
ALTER TABLE learning_run ADD CONSTRAINT learning_run_run_type_check CHECK(run_type IN ('standard','random','search'));
ALTER TABLE learning_run ADD CONSTRAINT learning_run_search_practice CHECK(run_type<>'search' OR mode='practice');
CREATE TABLE user_preference (
 profile_id uuid PRIMARY KEY REFERENCES anonymous_profile,
 categories text[] NOT NULL DEFAULT '{}' CHECK(categories <@ ARRAY['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T']::text[] AND cardinality(categories)<=14),
 question_count text NOT NULL DEFAULT '20' CHECK(question_count IN ('10','20','all')),
 auto_advance boolean NOT NULL DEFAULT false,
 sound_enabled boolean NOT NULL DEFAULT false,
 color_scheme text NOT NULL DEFAULT 'system' CHECK(color_scheme IN ('light','dark','system')),
 text_size text NOT NULL DEFAULT 'standard' CHECK(text_size IN ('small','standard','large')),
 revision bigint NOT NULL DEFAULT 1 CHECK(revision>0),
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE progress_clear_challenge (
 token_sha256 text PRIMARY KEY CHECK(token_sha256 ~ '^[0-9a-f]{64}$'),
 profile_id uuid NOT NULL REFERENCES anonymous_profile,
 prepared_fingerprint text NOT NULL,
 expires_at timestamptz NOT NULL DEFAULT clock_timestamp()+interval '5 minutes',
 used_at timestamptz,
 result jsonb,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX progress_clear_profile ON progress_clear_challenge(profile_id,created_at DESC);
-- Minimal retry tombstones stop delayed pre-clear POSTs recreating deleted runs.
CREATE TABLE cleared_run_request (
 profile_id uuid NOT NULL REFERENCES anonymous_profile,
 request_id uuid NOT NULL,
 cleared_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(profile_id,request_id)
);
-- No progress is cleared, and no existing preferences/history are rewritten here.
COMMIT;
