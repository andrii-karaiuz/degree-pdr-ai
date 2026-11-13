BEGIN;
CREATE TABLE bank_release (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    edition text NOT NULL UNIQUE,
    source_url text NOT NULL,
    order_date date NOT NULL,
    order_number text NOT NULL,
    rights_status text NOT NULL CHECK (rights_status IN ('unclear','permitted','restricted')),
    rights_evidence text,
    scope text NOT NULL CHECK(scope IN ('sample','full')),
    reviewer text NOT NULL,
    reviewed_at timestamptz NOT NULL,
    imported_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE source_document (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    release_id bigint NOT NULL REFERENCES bank_release,
    kind text NOT NULL CHECK (kind IN ('questions','answers','order')),
    url text NOT NULL,
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    page_count integer NOT NULL CHECK (page_count > 0),
    UNIQUE (release_id,kind)
);
CREATE TABLE topic (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    release_id bigint NOT NULL REFERENCES bank_release,
    code text NOT NULL,
    title text NOT NULL CHECK (length(trim(title)) > 0),
    UNIQUE (release_id,code), UNIQUE(id,release_id)
);
CREATE TABLE vehicle_category (code text PRIMARY KEY);
CREATE TABLE question (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    release_id bigint NOT NULL REFERENCES bank_release,
    topic_id bigint NOT NULL,
    source_key text NOT NULL,
    body text NOT NULL CHECK (length(trim(body)) > 0),
    source_pages integer[] NOT NULL CHECK (cardinality(source_pages) > 0),
    content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    reviewed_at timestamptz NOT NULL,
    FOREIGN KEY(topic_id,release_id) REFERENCES topic(id,release_id),
    UNIQUE(release_id,source_key), UNIQUE(id,release_id)
);
CREATE TABLE answer_option (
    question_id bigint NOT NULL REFERENCES question,
    ordinal smallint NOT NULL CHECK (ordinal BETWEEN 1 AND 5),
    body text NOT NULL CHECK (length(trim(body)) > 0),
    is_correct boolean NOT NULL,
    answer_source_page integer CHECK(answer_source_page > 0),
    PRIMARY KEY(question_id,ordinal),
    CHECK (NOT is_correct OR answer_source_page IS NOT NULL)
);
CREATE UNIQUE INDEX one_correct_option ON answer_option(question_id) WHERE is_correct;
-- Deferred checks allow inserting the question and its options in one transaction.
CREATE FUNCTION check_question_options() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE qid bigint; n integer; correct integer; lo integer; hi integer;
BEGIN
    IF TG_TABLE_NAME = 'question' THEN qid := NEW.id;
    ELSIF TG_OP = 'DELETE' THEN qid := OLD.question_id;
    ELSE qid := NEW.question_id; END IF;
    IF NOT EXISTS (SELECT 1 FROM question WHERE id=qid) THEN RETURN NULL; END IF;
    SELECT count(*), count(*) FILTER(WHERE is_correct), min(ordinal), max(ordinal)
      INTO n,correct,lo,hi FROM answer_option WHERE question_id=qid;
    IF n NOT BETWEEN 2 AND 5 OR correct <> 1 OR lo <> 1 OR hi <> n THEN
        RAISE EXCEPTION 'Invalid options for question %', qid;
    END IF;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER question_options_after_question AFTER INSERT OR UPDATE ON question
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_question_options();
CREATE CONSTRAINT TRIGGER question_options_after_option AFTER INSERT OR UPDATE OR DELETE ON answer_option
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_question_options();
-- Preserve the meaning of historical answers. Corrections require a new release.
CREATE FUNCTION reject_bank_edit() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Question revisions are immutable; import a new release'; END $$;
CREATE TRIGGER immutable_question BEFORE UPDATE OR DELETE ON question
 FOR EACH ROW EXECUTE FUNCTION reject_bank_edit();
CREATE TRIGGER immutable_option BEFORE UPDATE OR DELETE ON answer_option
 FOR EACH ROW EXECUTE FUNCTION reject_bank_edit();
CREATE TABLE question_category (
    question_id bigint REFERENCES question,
    category_code text REFERENCES vehicle_category,
    PRIMARY KEY(question_id,category_code)
);
CREATE TABLE media_asset (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    release_id bigint NOT NULL REFERENCES bank_release,
    local_path text NOT NULL,
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    source_page integer NOT NULL CHECK (source_page > 0),
    rights_status text NOT NULL CHECK (rights_status IN ('unclear','permitted','restricted')),
    UNIQUE(release_id,sha256,source_page), UNIQUE(id,release_id)
);
CREATE TABLE question_media (
    question_id bigint NOT NULL,
    release_id bigint NOT NULL,
    media_id bigint NOT NULL,
    ordinal integer NOT NULL CHECK(ordinal > 0),
    FOREIGN KEY(question_id,release_id) REFERENCES question(id,release_id),
    FOREIGN KEY(media_id,release_id) REFERENCES media_asset(id,release_id),
    PRIMARY KEY(question_id,ordinal)
);
CREATE TABLE pdr_reference (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    edition_date date NOT NULL,
    clause text NOT NULL,
    official_url text NOT NULL,
    UNIQUE(edition_date,clause)
);
CREATE TABLE question_pdr (
    question_id bigint REFERENCES question,
    reference_id bigint REFERENCES pdr_reference,
    verified_at timestamptz NOT NULL,
    PRIMARY KEY(question_id,reference_id)
);
CREATE TABLE video_lecture (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    youtube_id text NOT NULL UNIQUE CHECK(youtube_id ~ '^[A-Za-z0-9_-]{11}$'),
    title text NOT NULL,
    checked_at timestamptz
);
CREATE TABLE video_segment (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    video_id bigint NOT NULL REFERENCES video_lecture,
    start_seconds integer NOT NULL CHECK(start_seconds >= 0),
    end_seconds integer CHECK(end_seconds > start_seconds),
    UNIQUE(video_id,start_seconds)
);
CREATE TABLE question_video (
    question_id bigint REFERENCES question,
    segment_id bigint REFERENCES video_segment,
    PRIMARY KEY(question_id,segment_id)
);
CREATE TABLE topic_video (
    topic_id bigint REFERENCES topic,
    segment_id bigint REFERENCES video_segment,
    PRIMARY KEY(topic_id,segment_id)
);
-- Pseudonymous learner identifiers; authentication belongs to the future backend.
CREATE TABLE learner (id uuid PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE test_session (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    learner_id uuid NOT NULL REFERENCES learner,
    release_id bigint NOT NULL REFERENCES bank_release,
    mode text NOT NULL CHECK(mode IN ('practice','exam','mistakes','adaptive')),
    category_code text REFERENCES vehicle_category,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz CHECK(finished_at >= started_at),
    UNIQUE(id,release_id)
);
CREATE TABLE session_question (
    session_id bigint NOT NULL,
    release_id bigint NOT NULL,
    position integer NOT NULL CHECK(position > 0),
    question_id bigint NOT NULL,
    FOREIGN KEY(session_id,release_id) REFERENCES test_session(id,release_id),
    FOREIGN KEY(question_id,release_id) REFERENCES question(id,release_id),
    PRIMARY KEY(session_id,position), UNIQUE(session_id,question_id)
);
CREATE TABLE answer_event (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id bigint NOT NULL,
    question_id bigint NOT NULL,
    selected_ordinal smallint,
    answered_at timestamptz NOT NULL DEFAULT now(),
    elapsed_ms integer NOT NULL CHECK(elapsed_ms >= 0),
    FOREIGN KEY(session_id,question_id) REFERENCES session_question(session_id,question_id),
    FOREIGN KEY(question_id,selected_ordinal) REFERENCES answer_option(question_id,ordinal)
);
CREATE INDEX answer_history ON answer_event(session_id,question_id,answered_at DESC,id DESC);
CREATE VIEW evaluated_answer AS
 SELECT e.*, coalesce(o.is_correct,false) AS is_correct
 FROM answer_event e LEFT JOIN answer_option o
 ON (o.question_id,o.ordinal)=(e.question_id,e.selected_ordinal);
-- Latest attempt per learner/question, rather than counting every repeated click.
CREATE VIEW mistakes_to_repeat AS
 SELECT * FROM (
   SELECT DISTINCT ON (s.learner_id,e.question_id) s.learner_id,e.*
   FROM evaluated_answer e JOIN test_session s ON s.id=e.session_id
   ORDER BY s.learner_id,e.question_id,e.answered_at DESC,e.id DESC
 ) latest WHERE NOT is_correct;
CREATE TABLE model_version (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL, version text NOT NULL,
    trained_through timestamptz,
    parameters jsonb NOT NULL DEFAULT '{}',
    metrics jsonb NOT NULL DEFAULT '{}',
    UNIQUE(name,version)
);
CREATE TABLE learner_topic_state (
    learner_id uuid REFERENCES learner,
    topic_id bigint REFERENCES topic,
    model_id bigint NOT NULL REFERENCES model_version,
    mastery double precision NOT NULL CHECK(mastery BETWEEN 0 AND 1),
    evidence_count integer NOT NULL CHECK(evidence_count >= 0),
    computed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(learner_id,topic_id,model_id)
);
CREATE TABLE recommendation (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    learner_id uuid NOT NULL REFERENCES learner,
    model_id bigint NOT NULL REFERENCES model_version,
    question_id bigint REFERENCES question,
    topic_id bigint REFERENCES topic,
    score double precision NOT NULL,
    reason jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK(num_nonnulls(question_id,topic_id)=1)
);
CREATE INDEX learner_sessions ON test_session(learner_id,started_at DESC);
CREATE INDEX question_topic ON question(topic_id);
CREATE INDEX recommendation_history ON recommendation(learner_id,created_at DESC);
COMMIT;
