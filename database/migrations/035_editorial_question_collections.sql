BEGIN;
-- Historical video seeds/sources and existing first-answer statistics stay intact.
CREATE TABLE hardest_editorial_import (
 export_sha256 text PRIMARY KEY CHECK(export_sha256 ~ '^[a-f0-9]{64}$'),
 bank_manifest_id text NOT NULL CHECK(bank_manifest_id ~ '^[a-f0-9]{64}$'),
 approved_payload jsonb NOT NULL,
 imported_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE hardest_editorial_member (
 question_id bigint PRIMARY KEY REFERENCES learning_question_ref(question_id),
 collection text NOT NULL CHECK(collection IN ('main','author')),
 initial_rank integer UNIQUE CHECK(initial_rank BETWEEN 1 AND 100),
 initial_score integer CHECK(initial_score BETWEEN 20 AND 120),
 question_sha256 text NOT NULL CHECK(question_sha256 ~ '^[a-f0-9]{64}$'),
 source_kind text NOT NULL DEFAULT 'editorial_addition' CHECK(source_kind='editorial_addition'),
 approval_export_sha256 text NOT NULL REFERENCES hardest_editorial_import(export_sha256),
 evidence jsonb NOT NULL,
 approved_at timestamptz NOT NULL,
 imported_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK((collection='main' AND initial_rank IS NOT NULL AND initial_score IS NOT NULL)
    OR (collection='author' AND initial_rank IS NULL AND initial_score IS NULL))
);
CREATE FUNCTION guard_editorial_member() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 PERFORM pg_advisory_xact_lock(173742134);
 IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Editorial approval/source history is immutable'; END IF;
 IF EXISTS(SELECT 1 FROM hardest_question_seed WHERE question_id=NEW.question_id) THEN
  RAISE EXCEPTION 'Question already belongs to historical main selection';
 END IF;
 IF NEW.collection='main' AND (
  (SELECT count(*) FROM hardest_question_seed)+(SELECT count(*) FROM hardest_editorial_member WHERE collection='main')>=100
  OR EXISTS(SELECT 1 FROM hardest_question_seed WHERE initial_rank=NEW.initial_rank)) THEN
  RAISE EXCEPTION 'Main selection has no available slot or rank is already used';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_editorial_membership BEFORE INSERT OR UPDATE OR DELETE ON hardest_editorial_member
 FOR EACH ROW EXECUTE FUNCTION guard_editorial_member();

-- Current placement is independent of original provenance/editorial approval.
CREATE TABLE hardest_collection_state (
 question_id bigint PRIMARY KEY REFERENCES learning_question_ref(question_id),
 collection text CHECK(collection IN ('main','author')),
 position integer CHECK(position BETWEEN 1 AND 100),
 changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(position) DEFERRABLE INITIALLY DEFERRED,
 CHECK((collection IS NOT NULL AND collection='main' AND position IS NOT NULL)
    OR (collection IS DISTINCT FROM 'main' AND position IS NULL))
);
CREATE INDEX hardest_collection_position ON hardest_collection_state(collection,position);
CREATE TABLE hardest_collection_event (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 question_id bigint NOT NULL REFERENCES learning_question_ref(question_id),
 from_collection text CHECK(from_collection IN ('main','author')),
 to_collection text CHECK(to_collection IN ('main','author')),
 from_position integer,
 to_position integer,
 reason text NOT NULL,
 occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TRIGGER immutable_editorial_import BEFORE UPDATE OR DELETE ON hardest_editorial_import
 FOR EACH ROW EXECUTE FUNCTION preserve_hardest_seed();
CREATE TRIGGER immutable_collection_event BEFORE UPDATE OR DELETE ON hardest_collection_event
 FOR EACH ROW EXECUTE FUNCTION preserve_hardest_seed();
CREATE FUNCTION sync_hardest_collections(reason text DEFAULT 'statistics') RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 PERFORM pg_advisory_xact_lock(173742134);
 WITH eligible AS MATERIALIZED (
  SELECT r.question_id,row_number() OVER (ORDER BY r.current_score DESC,r.real_attempts DESC,
      coalesce(s.initial_rank,e.initial_rank) NULLS LAST,r.question_id)::integer AS position
  FROM hardest_question_rating r JOIN practice_question q ON q.id=r.question_id
  LEFT JOIN hardest_question_seed s ON s.question_id=r.question_id
  LEFT JOIN hardest_editorial_member e ON e.question_id=r.question_id
  WHERE s.question_id IS NOT NULL OR e.collection='main' OR (r.real_attempts>=20 AND r.wrong_answers>0)
 ), top_questions AS MATERIALIZED (SELECT * FROM eligible WHERE position<=100),
 universe AS (
  SELECT question_id FROM hardest_question_seed UNION SELECT question_id FROM hardest_editorial_member
  UNION SELECT question_id FROM hardest_collection_state UNION SELECT question_id FROM top_questions
 ), desired AS MATERIALIZED (
  SELECT u.question_id,t.position,CASE WHEN t.question_id IS NOT NULL THEN 'main'
   WHEN s.question_id IS NOT NULL OR e.question_id IS NOT NULL THEN 'author' END AS collection
  FROM universe u LEFT JOIN top_questions t USING(question_id)
  LEFT JOIN hardest_question_seed s USING(question_id) LEFT JOIN hardest_editorial_member e USING(question_id)
 ), changed AS MATERIALIZED (
  SELECT d.*,old.collection AS previous_collection,old.position AS previous_position,
    old.question_id IS NULL AS is_new
  FROM desired d LEFT JOIN hardest_collection_state old USING(question_id)
  WHERE old.question_id IS NULL OR (old.collection,old.position) IS DISTINCT FROM (d.collection,d.position)
 ), events AS (
  INSERT INTO hardest_collection_event(question_id,from_collection,to_collection,from_position,to_position,reason)
  SELECT question_id,previous_collection,collection,previous_position,position,reason FROM changed
  WHERE is_new OR previous_collection IS DISTINCT FROM collection RETURNING id
 ) INSERT INTO hardest_collection_state(question_id,collection,position)
 SELECT question_id,collection,position FROM changed
 ON CONFLICT(question_id) DO UPDATE SET collection=excluded.collection,position=excluded.position,changed_at=clock_timestamp();
END $$;

-- Preserve the established smoothing/counting algorithm; only add placement sync.
ALTER FUNCTION refresh_hardest_ranking(bigint) RENAME TO refresh_hardest_ranking_base;
CREATE FUNCTION refresh_hardest_ranking(target_question bigint DEFAULT NULL) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 PERFORM refresh_hardest_ranking_base(target_question);
 PERFORM sync_hardest_collections('statistics');
END $$;
-- Recompile callers of the renamed function even in long-lived API sessions.
CREATE OR REPLACE FUNCTION update_hardest_from_answer() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='INSERT' THEN
  IF EXISTS(SELECT 1 FROM learning_run WHERE id=NEW.run_id AND mode='practice' AND analytics_origin='learner') THEN
   PERFORM refresh_hardest_ranking(NEW.question_id);
  END IF;
 ELSE
  PERFORM refresh_hardest_ranking(OLD.question_id);
 END IF;
 RETURN NULL;
END $$;
SELECT sync_hardest_collections('initialization');
COMMIT;
