BEGIN;
CREATE TABLE hardest_question_seed (
 question_id bigint PRIMARY KEY REFERENCES learning_question_ref(question_id),
 initial_rank integer NOT NULL UNIQUE CHECK(initial_rank>0),
 initial_score integer NOT NULL CHECK(initial_score BETWEEN 20 AND 120),
 question_sha256 text NOT NULL CHECK(question_sha256 ~ '^[a-f0-9]{64}$'),
 evidence jsonb NOT NULL,
 imported_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE hardest_question_source (
 question_id bigint NOT NULL REFERENCES hardest_question_seed(question_id),
 youtube_id text NOT NULL CHECK(youtube_id ~ '^[A-Za-z0-9_-]{11}$'),
 video_title text NOT NULL,
 start_seconds integer NOT NULL CHECK(start_seconds>=0),
 evidence jsonb NOT NULL,
 PRIMARY KEY(question_id,youtube_id,start_seconds)
);
CREATE TABLE hardest_question_rating (
 question_id bigint PRIMARY KEY REFERENCES learning_question_ref(question_id),
 real_attempts integer NOT NULL DEFAULT 0 CHECK(real_attempts>=0),
 wrong_answers integer NOT NULL DEFAULT 0 CHECK(wrong_answers BETWEEN 0 AND real_attempts),
 error_rate numeric CHECK(error_rate BETWEEN 0 AND 1),
 smoothed_error_rate numeric NOT NULL CHECK(smoothed_error_rate BETWEEN 0 AND 1),
 evidence_weight numeric NOT NULL CHECK(evidence_weight BETWEEN 0 AND 1),
 current_score numeric NOT NULL CHECK(current_score BETWEEN 20 AND 120),
 calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK((real_attempts=0 AND error_rate IS NULL) OR (real_attempts>0 AND error_rate IS NOT NULL))
);
CREATE FUNCTION preserve_hardest_seed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Historical video selection is immutable; append a new reviewed source instead'; END $$;
CREATE TRIGGER immutable_hardest_seed BEFORE UPDATE OR DELETE ON hardest_question_seed
 FOR EACH ROW EXECUTE FUNCTION preserve_hardest_seed();
CREATE TRIGGER immutable_hardest_source BEFORE UPDATE OR DELETE ON hardest_question_source
 FOR EACH ROW EXECUTE FUNCTION preserve_hardest_seed();

-- Bayesian prior strength 10; empirical weight n/(n+40). A first answer from
-- one anonymous profile contributes once, regardless of repeat runs/categories.
CREATE FUNCTION refresh_hardest_ranking(target_question bigint DEFAULT NULL) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 PERFORM pg_advisory_xact_lock(173742134);
 WITH first_answers AS (
  SELECT DISTINCT ON(a.profile_id,a.question_id) a.question_id,a.is_correct
  FROM learning_attempt a JOIN learning_run r ON r.id=a.run_id
  WHERE r.analytics_origin='learner' AND r.mode='practice'
   AND (target_question IS NULL OR a.question_id=target_question)
  ORDER BY a.profile_id,a.question_id,a.answered_at,a.id
 ), totals AS (
  SELECT question_id,count(*)::integer AS n,count(*) FILTER(WHERE NOT is_correct)::integer AS errors
  FROM first_answers GROUP BY question_id
 ), inputs AS (
  SELECT q.id AS question_id,coalesce(t.n,0) AS n,coalesce(t.errors,0) AS errors,
   coalesce(s.initial_score,20)::numeric AS prior_score,
   CASE WHEN s.question_id IS NULL THEN .5 ELSE greatest(.05,least(.95,(s.initial_score-20)/100.0)) END AS prior_rate
  FROM practice_question q LEFT JOIN hardest_question_seed s ON s.question_id=q.id
  LEFT JOIN totals t ON t.question_id=q.id
  WHERE target_question IS NULL OR q.id=target_question
 ), estimates AS (
  SELECT *, (errors+10*prior_rate)/(n+10) AS smoothed,n/(n+40.0) AS weight FROM inputs
 ) INSERT INTO hardest_question_rating(question_id,real_attempts,wrong_answers,error_rate,smoothed_error_rate,evidence_weight,current_score)
 SELECT question_id,n,errors,CASE WHEN n>0 THEN errors::numeric/n ELSE NULL END,smoothed,weight,
  round((1-weight)*prior_score+weight*(20+100*smoothed),6) FROM estimates
 ON CONFLICT(question_id) DO UPDATE SET
  real_attempts=excluded.real_attempts,wrong_answers=excluded.wrong_answers,error_rate=excluded.error_rate,
  smoothed_error_rate=excluded.smoothed_error_rate,evidence_weight=excluded.evidence_weight,
  current_score=excluded.current_score,calculated_at=clock_timestamp()
 WHERE (hardest_question_rating.real_attempts,hardest_question_rating.wrong_answers,hardest_question_rating.current_score)
 IS DISTINCT FROM (excluded.real_attempts,excluded.wrong_answers,excluded.current_score);
END $$;

CREATE FUNCTION update_hardest_from_answer() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='INSERT' THEN
  IF EXISTS(SELECT 1 FROM learning_run WHERE id=NEW.run_id AND mode='practice' AND analytics_origin='learner') THEN
   PERFORM refresh_hardest_ranking(NEW.question_id);
  END IF;
 ELSE
  -- Respect an explicit future deletion of personal history as well. This
  -- trigger itself never deletes or updates any attempt/profile/history row.
  PERFORM refresh_hardest_ranking(OLD.question_id);
 END IF;
 RETURN NULL;
END $$;
CREATE TRIGGER hardest_new_answer AFTER INSERT OR DELETE ON learning_attempt
 FOR EACH ROW EXECUTE FUNCTION update_hardest_from_answer();
CREATE INDEX hardest_rating_order ON hardest_question_rating(current_score DESC,question_id);
COMMIT;
