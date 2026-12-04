BEGIN;

DROP TRIGGER notice_learning_attempt ON learning_attempt;
DROP FUNCTION notice_learning_attempt();
ALTER TABLE account_notification_settings DROP COLUMN daily_goal;
ALTER TABLE account_learning_day DROP COLUMN goal;
ALTER TABLE account_learning_day RENAME COLUMN completed_at TO qualified_at;
ALTER TABLE account_learning_day ADD COLUMN reading_ms integer NOT NULL DEFAULT 0 CHECK(reading_ms BETWEEN 0 AND 180000),
    ADD COLUMN video_ms integer NOT NULL DEFAULT 0 CHECK(video_ms BETWEEN 0 AND 180000);

CREATE TABLE account_study_clock (
    account_id uuid PRIMARY KEY REFERENCES learner_account,
    clock_id uuid NOT NULL,
    session_id uuid NOT NULL,
    kind text NOT NULL CHECK(kind IN ('theory','video')),
    content_id bigint NOT NULL,
    sequence integer NOT NULL,
    tick_at timestamptz NOT NULL
);

CREATE FUNCTION qualify_learning_day(owner_id uuid, study_day date, qualified timestamptz)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    UPDATE account_learning_day SET qualified_at=qualified
        WHERE account_id=owner_id AND local_day=study_day AND qualified_at IS NULL;
    IF FOUND THEN PERFORM notice_enqueue('streak_day',owner_id,study_day::text); END IF;
END;
$$;

CREATE FUNCTION notice_learning_attempt() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    study_day date;
    answered_count integer;
BEGIN
    SELECT (NEW.answered_at AT TIME ZONE coalesce(s.timezone,'Europe/Kyiv'))::date INTO study_day
        FROM learner_account a JOIN learning_run r ON r.id=NEW.run_id AND r.mode='practice'
        LEFT JOIN account_notification_settings s ON s.account_id=a.id
        WHERE a.id=NEW.profile_id AND a.deleted_at IS NULL;
    IF NOT FOUND THEN RETURN NEW; END IF;
    INSERT INTO account_learning_day(account_id,local_day) VALUES(NEW.profile_id,study_day) ON CONFLICT DO NOTHING;
    INSERT INTO account_learning_day_question(account_id,local_day,question_id)
        VALUES(NEW.profile_id,study_day,NEW.question_id) ON CONFLICT DO NOTHING;
    IF FOUND THEN
        UPDATE account_learning_day SET answered=answered+1
            WHERE account_id=NEW.profile_id AND local_day=study_day RETURNING answered INTO answered_count;
        IF answered_count>=10 THEN PERFORM qualify_learning_day(NEW.profile_id,study_day,NEW.answered_at); END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER notice_learning_attempt AFTER INSERT ON learning_attempt
    FOR EACH ROW EXECUTE FUNCTION notice_learning_attempt();

CREATE FUNCTION notice_learning_exam() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    study_day date;
BEGIN
    SELECT (NEW.ended_at AT TIME ZONE coalesce(s.timezone,'Europe/Kyiv'))::date INTO study_day
        FROM learner_account a LEFT JOIN account_notification_settings s ON s.account_id=a.id
        WHERE a.id=NEW.profile_id AND a.deleted_at IS NULL;
    IF FOUND THEN
        INSERT INTO account_learning_day(account_id,local_day) VALUES(NEW.profile_id,study_day) ON CONFLICT DO NOTHING;
        PERFORM qualify_learning_day(NEW.profile_id,study_day,NEW.ended_at);
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER notice_learning_exam AFTER UPDATE OF status ON exam_attempt
    FOR EACH ROW WHEN (OLD.status='active' AND NEW.status<>'active'
        AND NEW.finish_reason IN ('completed','third_error','timeout') AND NEW.unanswered_count<20)
    EXECUTE FUNCTION notice_learning_exam();

CREATE OR REPLACE FUNCTION notice_account_deleted() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM account_notice_event WHERE account_id=NEW.id;
    DELETE FROM account_notification WHERE account_id=NEW.id;
    DELETE FROM account_notification_settings WHERE account_id=NEW.id;
    DELETE FROM account_learning_day WHERE account_id=NEW.id;
    DELETE FROM account_study_clock WHERE account_id=NEW.id;
    RETURN NEW;
END;
$$;

-- Restore calendar days only from saved practice/exam evidence. Previously recorded
-- unique question IDs are retained even if the learner later cleared practice history.
WITH proof AS MATERIALIZED (
    SELECT DISTINCT a.profile_id,
        (a.answered_at AT TIME ZONE coalesce(s.timezone,'Europe/Kyiv'))::date AS day,a.question_id
    FROM learning_attempt a JOIN learning_run r ON r.id=a.run_id AND r.mode='practice'
    JOIN learner_account l ON l.id=a.profile_id AND l.deleted_at IS NULL
    LEFT JOIN account_notification_settings s ON s.account_id=l.id
), inserted_days AS (
    INSERT INTO account_learning_day(account_id,local_day) SELECT DISTINCT profile_id,day FROM proof
        ON CONFLICT DO NOTHING RETURNING account_id,local_day
)
INSERT INTO account_learning_day_question(account_id,local_day,question_id)
SELECT profile_id,day,question_id FROM proof ON CONFLICT DO NOTHING;

WITH recorded AS (
    SELECT account_id,local_day,count(*) AS answered FROM account_learning_day_question GROUP BY account_id,local_day
)
UPDATE account_learning_day d SET answered=r.answered,
    qualified_at=CASE WHEN r.answered>=10 THEN
        coalesce(d.qualified_at,d.local_day::timestamp AT TIME ZONE 'Europe/Kyiv') END
FROM recorded r WHERE (d.account_id,d.local_day)=(r.account_id,r.local_day);

INSERT INTO account_learning_day(account_id,local_day,qualified_at)
SELECT e.profile_id,(e.ended_at AT TIME ZONE coalesce(s.timezone,'Europe/Kyiv'))::date AS day,min(e.ended_at)
FROM exam_attempt e JOIN learner_account a ON a.id=e.profile_id AND a.deleted_at IS NULL
LEFT JOIN account_notification_settings s ON s.account_id=a.id
WHERE e.status<>'active' AND e.finish_reason IN ('completed','third_error','timeout') AND e.unanswered_count<20
GROUP BY e.profile_id,day
ON CONFLICT(account_id,local_day) DO UPDATE
    SET qualified_at=coalesce(account_learning_day.qualified_at,excluded.qualified_at);

UPDATE account_notice_event SET processed_at=coalesce(processed_at,now()) WHERE kind='goal' AND processed_at IS NULL;
UPDATE account_notification SET dismissed_at=now() WHERE dismissed_at IS NULL AND
    (event_key='first-goal' OR event_key LIKE 'streak:%' OR
     (category='learning' AND (title ILIKE '%ціл%' OR body ILIKE '%ціл%')));

COMMIT;
