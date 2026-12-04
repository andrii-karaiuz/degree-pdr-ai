BEGIN;

-- Additive account metadata. No purchase, answer, question or exam result is changed.
ALTER TABLE learner_account
    ADD COLUMN created_at timestamptz,
    ADD COLUMN last_login_at timestamptz,
    ADD COLUMN blocked_until timestamptz,
    ADD COLUMN ranking_hidden_until timestamptz;
UPDATE learner_account a SET created_at=coalesce(
    (SELECT min(created_at) FROM account_audit WHERE target_id=a.id AND action='account_created'),
    (SELECT min(verified_at) FROM account_identity WHERE account_id=a.id),
    (SELECT created_at FROM anonymous_profile WHERE id=a.id));
ALTER TABLE learner_account ALTER COLUMN created_at SET NOT NULL;
ALTER TABLE learner_account ALTER COLUMN created_at SET DEFAULT now();
UPDATE learner_account a SET last_login_at=coalesce(
    (SELECT max(created_at) FROM account_audit WHERE target_id=a.id AND action='sign_in'),
    (SELECT max(signed_in_at) FROM account_device WHERE account_id=a.id));

-- Older runs lack proof of their launch topic. NULL deliberately earns no topic bonus.
ALTER TABLE learning_run ADD COLUMN ranking_topic_id bigint REFERENCES topic,
    ADD COLUMN ranking_topic_questions bigint[];

-- One durable event per account and stable subject. No FK to erasable learning sessions:
-- clearing practice history must not make an already rewarded event earnable again.
CREATE TABLE account_rating_event (
    account_id uuid NOT NULL REFERENCES learner_account,
    kind text NOT NULL CHECK(kind IN ('question','perfect_topic','passed_exam')),
    subject text NOT NULL,
    points integer NOT NULL,
    source_run uuid,
    earned_at timestamptz NOT NULL,
    evidence jsonb NOT NULL DEFAULT '{}',
    PRIMARY KEY(account_id,kind,subject),
    CHECK(points=CASE kind WHEN 'question' THEN 1 WHEN 'perfect_topic' THEN 5 WHEN 'passed_exam' THEN 3 END)
);
CREATE INDEX account_rating_source ON account_rating_event(source_run);

CREATE FUNCTION sync_account_rating(target uuid DEFAULT NULL) RETURNS void LANGUAGE sql AS $$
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
        AND r.mode='practice' AND r.run_type='standard' AND r.selection_filter='all'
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

CREATE VIEW account_rating_totals AS
    SELECT account_id,count(*) FILTER(WHERE kind='question') AS unique_questions,
        count(*) FILTER(WHERE kind='perfect_topic') AS perfect_topics,
        count(*) FILTER(WHERE kind='passed_exam') AS passed_exams,sum(points)::bigint AS points
    FROM account_rating_event GROUP BY account_id;

CREATE TABLE account_public_name (
    account_id uuid NOT NULL REFERENCES learner_account,
    source text NOT NULL CHECK(source IN ('name','nickname')),
    value text NOT NULL,
    status text NOT NULL CHECK(status IN ('approved','pending','rejected')),
    reason text NOT NULL DEFAULT '',
    requires_change boolean NOT NULL DEFAULT false,
    reviewed_by uuid REFERENCES learner_account,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(account_id,source)
);
CREATE INDEX account_name_pending ON account_public_name(updated_at) WHERE status='pending';

-- Stable ordinal places, including ties: points DESC, registration ASC, UUID ASC.
CREATE VIEW account_public_ranking AS
    SELECT a.id,m.value AS display_name,s.points,s.unique_questions,
        row_number() OVER(ORDER BY s.points DESC,a.created_at,a.id) AS position
    FROM learner_account a JOIN account_rating_totals s ON s.account_id=a.id
    JOIN account_public_name m ON m.account_id=a.id AND m.source=a.leaderboard_name_source
        AND m.status='approved' AND NOT m.requires_change AND btrim(m.value)<>''
        AND m.value=CASE WHEN a.leaderboard_name_source='name' THEN btrim(a.first_name||' '||a.last_name) ELSE a.nickname END
    WHERE a.leaderboard_visible AND a.role='learner' AND NOT a.is_test AND a.deleted_at IS NULL
        AND (a.blocked_until IS NULL OR a.blocked_until<=now())
        AND (a.ranking_hidden_until IS NULL OR a.ranking_hidden_until<=now()) AND s.points>0;
COMMIT;
