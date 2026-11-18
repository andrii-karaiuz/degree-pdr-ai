BEGIN;
-- Placement history is separate from immutable approvals, video priors and
-- learner statistics. A NULL collection means a permanently retained reserve.
ALTER TABLE hardest_collection_state
 ADD COLUMN school_position integer CHECK(school_position BETWEEN 1 AND 100),
 ADD COLUMN ever_main boolean NOT NULL DEFAULT false,
 ADD COLUMN last_main_exit_at timestamptz,
 ADD COLUMN last_main_position integer CHECK(last_main_position BETWEEN 1 AND 100),
 ADD COLUMN origin_kind text CHECK(origin_kind IN ('video','editorial','statistics')),
 ADD CONSTRAINT unique_school_slot UNIQUE(school_position) DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE hardest_collection_event
 ADD COLUMN from_school_position integer,
 ADD COLUMN to_school_position integer;

UPDATE hardest_collection_state st SET
 ever_main=coalesce(st.collection='main',false) OR EXISTS(SELECT 1 FROM hardest_collection_event ev
    WHERE ev.question_id=st.question_id AND (ev.from_collection='main' OR ev.to_collection='main')),
 last_main_exit_at=(SELECT max(ev.occurred_at) FROM hardest_collection_event ev
    WHERE ev.question_id=st.question_id AND ev.from_collection='main' AND ev.to_collection IS DISTINCT FROM 'main'),
 last_main_position=(SELECT ev.from_position FROM hardest_collection_event ev
    WHERE ev.question_id=st.question_id AND ev.from_collection='main' AND ev.to_collection IS DISTINCT FROM 'main'
    ORDER BY ev.id DESC LIMIT 1),
 origin_kind=CASE WHEN EXISTS(SELECT 1 FROM hardest_question_seed s WHERE s.question_id=st.question_id) THEN 'video'
    WHEN EXISTS(SELECT 1 FROM hardest_editorial_member e WHERE e.question_id=st.question_id) THEN 'editorial' ELSE 'statistics' END;

CREATE OR REPLACE FUNCTION sync_hardest_collections(reason text DEFAULT 'statistics') RETURNS void LANGUAGE plpgsql AS $$
DECLARE stamp timestamptz:=clock_timestamp(); candidate_count integer; main_count integer; school_count integer;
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
 ), context AS MATERIALIZED (
  SELECT u.question_id,t.position,st.collection AS old_collection,st.position AS old_position,st.school_position,
   st.question_id IS NULL AS is_new,
   coalesce(st.ever_main,false) OR st.collection='main' OR t.question_id IS NOT NULL AS ever_main,
   CASE WHEN st.collection='main' AND t.question_id IS NULL THEN stamp ELSE st.last_main_exit_at END AS exit_at,
   CASE WHEN st.collection='main' AND t.question_id IS NULL THEN st.position ELSE st.last_main_position END AS last_main_position,
   coalesce(st.origin_kind,CASE WHEN s.question_id IS NOT NULL THEN 'video' WHEN e.question_id IS NOT NULL THEN 'editorial' ELSE 'statistics' END) AS origin_kind,
   e.approved_at,e.question_id IS NOT NULL AS editorial_approved,s.initial_rank AS video_rank,e.initial_rank AS editorial_rank
  FROM universe u LEFT JOIN top_questions t USING(question_id)
  LEFT JOIN hardest_collection_state st USING(question_id)
  LEFT JOIN hardest_question_seed s USING(question_id) LEFT JOIN hardest_editorial_member e USING(question_id)
 ), retained_school AS MATERIALIZED (
  SELECT question_id,school_position FROM context
  WHERE old_collection='author' AND position IS NULL AND school_position IS NOT NULL
 ), departures AS MATERIALIZED (
  -- Multiple simultaneous departures use the previous lowest rank first.
  SELECT question_id,row_number() OVER(ORDER BY old_position DESC,question_id) AS pair
  FROM context WHERE old_collection='main' AND position IS NULL
 ), promoted_school AS MATERIALIZED (
  SELECT school_position,row_number() OVER(ORDER BY school_position) AS pair
  FROM context WHERE old_collection='author' AND position IS NOT NULL AND school_position IS NOT NULL
 ), swaps AS MATERIALIZED (
  -- A: directly put a displaced main question into the promoted school slot.
  SELECT d.question_id,p.school_position FROM departures d JOIN promoted_school p USING(pair)
 ), occupied_school AS MATERIALIZED (
  SELECT * FROM retained_school UNION ALL SELECT * FROM swaps
 ), free_slots AS MATERIALIZED (
  SELECT slot,row_number() OVER(ORDER BY slot) AS place FROM generate_series(1,100) slot
  WHERE NOT EXISTS(SELECT 1 FROM occupied_school o WHERE o.school_position=slot)
 ), reserve_queue AS MATERIALIZED (
  -- B: a full school hundred is left untouched by an outside entrant.
  -- C: FIFO former main questions fill remaining vacancies before approved
  -- editorial reserve. Ties use the old main rank then the real question ID.
  SELECT c.question_id,row_number() OVER(ORDER BY
   CASE WHEN c.ever_main THEN 0 ELSE 1 END,
   CASE WHEN c.ever_main THEN c.exit_at END NULLS LAST,
   CASE WHEN c.ever_main THEN c.last_main_position END DESC NULLS LAST,
   c.approved_at NULLS LAST,coalesce(c.video_rank,c.editorial_rank) NULLS LAST,c.question_id) AS place
  FROM context c WHERE c.position IS NULL
   AND (c.ever_main OR c.editorial_approved)
   AND NOT EXISTS(SELECT 1 FROM occupied_school o WHERE o.question_id=c.question_id)
 ), school AS MATERIALIZED (
  SELECT * FROM occupied_school UNION ALL
  SELECT r.question_id,f.slot FROM reserve_queue r JOIN free_slots f USING(place)
 ), desired AS MATERIALIZED (
  SELECT c.*,s.school_position AS new_school_position,
   CASE WHEN c.position IS NOT NULL THEN 'main' WHEN s.question_id IS NOT NULL THEN 'author' END AS new_collection
  FROM context c LEFT JOIN school s USING(question_id)
 ), changed AS MATERIALIZED (
  SELECT * FROM desired WHERE is_new OR (old_collection,old_position,school_position)
   IS DISTINCT FROM (new_collection,position,new_school_position)
 ), events AS (
  INSERT INTO hardest_collection_event(question_id,from_collection,to_collection,from_position,to_position,
      from_school_position,to_school_position,reason)
  SELECT question_id,old_collection,new_collection,old_position,position,school_position,new_school_position,reason
  FROM changed RETURNING id
 ) INSERT INTO hardest_collection_state(question_id,collection,position,school_position,ever_main,
     last_main_exit_at,last_main_position,origin_kind)
 SELECT question_id,new_collection,position,new_school_position,coalesce(ever_main,false),exit_at,last_main_position,origin_kind FROM changed
 ON CONFLICT(question_id) DO UPDATE SET collection=excluded.collection,position=excluded.position,
  school_position=excluded.school_position,ever_main=excluded.ever_main,last_main_exit_at=excluded.last_main_exit_at,
  last_main_position=excluded.last_main_position,origin_kind=excluded.origin_kind,changed_at=stamp;

 SELECT count(*) FILTER(WHERE collection='main'),count(*) FILTER(WHERE collection='author'),
    count(*) FILTER(WHERE ever_main OR origin_kind IN ('video','editorial'))
 INTO main_count,school_count,candidate_count FROM hardest_collection_state;
 IF main_count=100 AND candidate_count>=200 AND school_count<>100 THEN
  RAISE EXCEPTION 'Linked hundred invariant failed: main %, school %, retained %',main_count,school_count,candidate_count;
 END IF;
END $$;
SELECT sync_hardest_collections('linked_hundreds_initialization');
ALTER TABLE hardest_collection_state
 ADD CONSTRAINT school_position_matches_collection CHECK((collection IS NOT DISTINCT FROM 'author')=(school_position IS NOT NULL)),
 ALTER COLUMN origin_kind SET NOT NULL;
COMMIT;
