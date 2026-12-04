BEGIN;
-- Eligibility is proved by the saved full topic set, even if a filter happened
-- to include that entire set (for example all questions are new).
CREATE OR REPLACE FUNCTION sync_account_rating(target uuid DEFAULT NULL) RETURNS void LANGUAGE sql AS $$
    INSERT INTO account_rating_event(account_id,kind,subject,points,source_run,earned_at)
    SELECT DISTINCT ON(t.profile_id,t.question_id) t.profile_id,'question',t.question_id::text,1,t.run_id,t.answered_at
    FROM learning_attempt t JOIN learning_run r ON r.id=t.run_id
    JOIN learner_account a ON a.id=t.profile_id
    WHERE (target IS NULL OR a.id=target) AND a.deleted_at IS NULL AND r.analytics_origin<>'test'
    ORDER BY t.profile_id,t.question_id,t.answered_at,t.id
    ON CONFLICT DO NOTHING;

    INSERT INTO account_rating_event(account_id,kind,subject,points,source_run,earned_at)
    SELECT e.profile_id,'passed_exam',e.run_id::text,3,e.run_id,e.ended_at
    FROM exam_attempt e JOIN learning_run r ON r.id=e.run_id JOIN learner_account a ON a.id=e.profile_id
    WHERE (target IS NULL OR a.id=target) AND a.deleted_at IS NULL AND r.analytics_origin<>'test'
        AND e.status='passed' AND e.ended_at IS NOT NULL
    ON CONFLICT DO NOTHING;

    INSERT INTO account_rating_event(account_id,kind,subject,points,source_run,earned_at,evidence)
    SELECT DISTINCT ON(r.profile_id,r.ranking_topic_id)
        r.profile_id,'perfect_topic',r.ranking_topic_id::text,5,r.id,r.finished_at,
        jsonb_build_object('question_ids',r.ranking_topic_questions)
    FROM learning_run r JOIN learner_account a ON a.id=r.profile_id
    WHERE (target IS NULL OR a.id=target) AND a.deleted_at IS NULL AND r.analytics_origin<>'test'
        AND r.mode='practice' AND r.run_type='standard'
        AND r.finished_at IS NOT NULL AND r.ranking_topic_id IS NOT NULL
        AND cardinality(r.ranking_topic_questions)>0
        AND r.ranking_topic_questions=ARRAY(
            SELECT question_id FROM learning_run_question WHERE run_id=r.id ORDER BY question_id)
        AND r.ranking_topic_questions=ARRAY(
            SELECT question_id FROM learning_attempt WHERE run_id=r.id AND is_correct ORDER BY question_id)
        AND NOT EXISTS(SELECT 1 FROM learning_attempt WHERE run_id=r.id AND NOT is_correct)
    ORDER BY r.profile_id,r.ranking_topic_id,r.finished_at,r.id
    ON CONFLICT DO NOTHING;
$$;
SELECT sync_account_rating();
COMMIT;
