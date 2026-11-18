BEGIN;
-- Placement only: approvals, priors and independent-answer scores are immutable
-- here. NULL placement retains overflow in reserve, with its original source.
CREATE OR REPLACE FUNCTION sync_hardest_collections(reason text DEFAULT 'statistics') RETURNS void LANGUAGE plpgsql AS $$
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
 ), school_queue AS MATERIALIZED (
  -- Explicit school choices precede displaced main questions. Stable ordering
  -- keeps the reserve deterministic; category filters never refill either list.
  SELECT u.question_id,row_number() OVER (ORDER BY
   CASE WHEN e.collection='author' THEN 0 ELSE 1 END,
   CASE WHEN e.collection='author' THEN e.approved_at END,
   coalesce(s.initial_rank,e.initial_rank) NULLS LAST,u.question_id) AS school_position
  FROM universe u LEFT JOIN top_questions t USING(question_id)
  LEFT JOIN hardest_question_seed s USING(question_id) LEFT JOIN hardest_editorial_member e USING(question_id)
  WHERE t.question_id IS NULL AND (s.question_id IS NOT NULL OR e.question_id IS NOT NULL)
 ), desired AS MATERIALIZED (
  SELECT u.question_id,t.position,CASE WHEN t.question_id IS NOT NULL THEN 'main'
   WHEN school.school_position<=100 THEN 'author' END AS collection
  FROM universe u LEFT JOIN top_questions t USING(question_id)
  LEFT JOIN school_queue school USING(question_id)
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
SELECT sync_hardest_collections('school_capacity_100');
COMMIT;
