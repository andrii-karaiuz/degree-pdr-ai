BEGIN;

CREATE TABLE account_notification_settings (
    account_id uuid PRIMARY KEY REFERENCES learner_account,
    reminders boolean NOT NULL DEFAULT true,
    daily_goal smallint NOT NULL DEFAULT 10 CHECK(daily_goal IN (5,10,20,30)),
    reminder_time time NOT NULL DEFAULT '19:00' CHECK(reminder_time BETWEEN '08:00' AND '21:00'),
    timezone text NOT NULL DEFAULT 'Europe/Kyiv',
    forum_replies boolean NOT NULL DEFAULT true,
    achievements boolean NOT NULL DEFAULT true,
    news boolean NOT NULL DEFAULT false
);
CREATE TABLE account_learning_day (
    account_id uuid NOT NULL REFERENCES learner_account,
    local_day date NOT NULL,
    goal smallint NOT NULL CHECK(goal IN (5,10,20,30)),
    answered integer NOT NULL DEFAULT 0,
    completed_at timestamptz,
    PRIMARY KEY(account_id,local_day)
);
CREATE TABLE account_learning_day_question (
    account_id uuid NOT NULL,
    local_day date NOT NULL,
    question_id bigint NOT NULL,
    PRIMARY KEY(account_id,local_day,question_id),
    FOREIGN KEY(account_id,local_day) REFERENCES account_learning_day ON DELETE CASCADE
);
CREATE TABLE account_notice_event (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind text NOT NULL,
    account_id uuid REFERENCES learner_account,
    subject text NOT NULL,
    payload jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    processed_at timestamptz,
    UNIQUE NULLS NOT DISTINCT (kind,account_id,subject)
);
CREATE INDEX account_notice_pending ON account_notice_event(id) WHERE processed_at IS NULL;
CREATE TABLE account_notification (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES learner_account,
    event_key text NOT NULL,
    category text NOT NULL CHECK(category IN
        ('learning','achievement','forum','security','account','admin','news','materials','update','promotion')),
    title text NOT NULL,
    body text NOT NULL,
    href text,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    read_at timestamptz,
    dismissed_at timestamptz,
    UNIQUE(account_id,event_key)
);
CREATE INDEX account_notification_feed ON account_notification(account_id,id DESC) WHERE dismissed_at IS NULL;
CREATE INDEX account_notification_unread ON account_notification(account_id,id DESC)
    WHERE dismissed_at IS NULL AND read_at IS NULL;
CREATE TABLE account_announcement (
    id uuid PRIMARY KEY,
    actor_id uuid NOT NULL REFERENCES learner_account,
    category text NOT NULL CHECK(category IN ('news','materials','update','promotion')),
    audience text NOT NULL CHECK(audience IN ('all','basic','pro')),
    title text NOT NULL,
    body text NOT NULL,
    href text,
    recipient_count integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX account_notice_repeat_audit ON account_audit(target_id,action,created_at DESC)
    WHERE action IN ('password_rejected','activation_rejected');

CREATE FUNCTION notice_enqueue(event_kind text, owner_id uuid, event_subject text, data jsonb DEFAULT '{}')
RETURNS void LANGUAGE sql AS $$
    INSERT INTO account_notice_event(kind,account_id,subject,payload)
    VALUES(event_kind,owner_id,event_subject,data) ON CONFLICT DO NOTHING;
$$;

CREATE FUNCTION notice_learning_attempt() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    local_date date;
    target smallint;
    completed timestamptz;
BEGIN
    SELECT (NEW.answered_at AT TIME ZONE coalesce(s.timezone,'Europe/Kyiv'))::date, coalesce(s.daily_goal,10)
      INTO local_date,target
      FROM learner_account a JOIN learning_run r ON r.id=NEW.run_id AND r.mode='practice'
      LEFT JOIN account_notification_settings s ON s.account_id=a.id
      WHERE a.id=NEW.profile_id AND a.deleted_at IS NULL;
    IF NOT FOUND THEN RETURN NEW; END IF;
    INSERT INTO account_learning_day(account_id,local_day,goal) VALUES(NEW.profile_id,local_date,target)
      ON CONFLICT DO NOTHING;
    INSERT INTO account_learning_day_question(account_id,local_day,question_id)
      VALUES(NEW.profile_id,local_date,NEW.question_id) ON CONFLICT DO NOTHING;
    IF FOUND THEN
        UPDATE account_learning_day SET answered=answered+1, completed_at=
            coalesce(completed_at,CASE WHEN answered+1>=goal THEN NEW.answered_at END)
          WHERE account_id=NEW.profile_id AND local_day=local_date RETURNING completed_at INTO completed;
        IF completed=NEW.answered_at THEN
            PERFORM notice_enqueue('goal',NEW.profile_id,local_date::text);
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER notice_learning_attempt AFTER INSERT ON learning_attempt
    FOR EACH ROW EXECUTE FUNCTION notice_learning_attempt();

CREATE FUNCTION notice_rating_achievement() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.earned_at < transaction_timestamp()-interval '2 minutes' THEN RETURN NEW; END IF;
    IF NEW.kind='question' AND (SELECT count(*) FROM account_rating_event
        WHERE account_id=NEW.account_id AND kind='question')=100 THEN
        PERFORM notice_enqueue('hundred',NEW.account_id,'first');
    ELSIF NEW.kind='perfect_topic' AND NOT EXISTS(SELECT 1 FROM account_rating_event
        WHERE account_id=NEW.account_id AND kind='perfect_topic' AND subject<>NEW.subject) THEN
        PERFORM notice_enqueue('perfect',NEW.account_id,'first');
    ELSIF NEW.kind='passed_exam' THEN
        PERFORM notice_enqueue('exam',NEW.account_id,NEW.subject);
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER notice_rating_achievement AFTER INSERT ON account_rating_event
    FOR EACH ROW EXECUTE FUNCTION notice_rating_achievement();

CREATE FUNCTION notice_account_audit() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    threshold integer;
    event_key text;
BEGIN
    IF NEW.target_id IS NOT NULL THEN
        IF NEW.action IN ('code_redeemed','liqpay_paid','password_changed','identity_linked_phone','account_block') THEN
            PERFORM notice_enqueue(NEW.action,NEW.target_id,NEW.id::text);
        ELSIF NEW.action='fourth_device_denied' THEN
            PERFORM notice_enqueue(NEW.action,NEW.target_id, floor(extract(epoch FROM NEW.created_at)/3600)::text);
        ELSIF NEW.action IN ('activation_rejected','password_rejected') THEN
            threshold := CASE NEW.action WHEN 'activation_rejected' THEN 3 ELSE 4 END;
            IF (SELECT count(*) FROM (SELECT 1 FROM account_audit
                WHERE target_id=NEW.target_id AND action=NEW.action
                AND created_at>=NEW.created_at-interval '20 minutes' LIMIT threshold) attempts) >= threshold THEN
                event_key := floor(extract(epoch FROM NEW.created_at)/3600)::text;
                PERFORM notice_enqueue(NEW.action,NEW.target_id,event_key);
            END IF;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER notice_account_audit AFTER INSERT ON account_audit
    FOR EACH ROW EXECUTE FUNCTION notice_account_audit();

CREATE FUNCTION notice_access_removed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM notice_enqueue('access_revoke',NEW.id,extract(epoch FROM clock_timestamp())::text);
    RETURN NEW;
END;
$$;
CREATE TRIGGER notice_access_removed AFTER UPDATE OF school_access ON learner_account
    FOR EACH ROW WHEN (OLD.school_access AND NOT NEW.school_access AND NEW.deleted_at IS NULL)
    EXECUTE FUNCTION notice_access_removed();

CREATE FUNCTION notice_trusted_device() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    event_key text;
BEGIN
    IF NEW.slot IS NULL OR (TG_OP='UPDATE' AND OLD.slot IS NOT NULL) THEN RETURN NEW; END IF;
    event_key := NEW.id::text || ':' || extract(epoch FROM NEW.trusted_since)::text;
    PERFORM notice_enqueue('trusted_device',NEW.account_id,event_key);
    IF (SELECT count(*) FROM account_device WHERE account_id=NEW.account_id AND slot IS NOT NULL)=3 THEN
        PERFORM notice_enqueue('third_device',NEW.account_id,event_key);
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER notice_trusted_device AFTER INSERT OR UPDATE OF slot ON account_device
    FOR EACH ROW EXECUTE FUNCTION notice_trusted_device();

CREATE FUNCTION notice_forum_topic() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.kind<>'question' OR NEW.author_id IS NULL THEN RETURN NEW; END IF;
    IF TG_OP='INSERT' THEN
        PERFORM notice_enqueue('forum_new',NEW.author_id,NEW.id::text);
    ELSIF OLD.status IS DISTINCT FROM NEW.status THEN
        IF NEW.status='published' AND length(NEW.answer)>0 THEN
            PERFORM notice_enqueue('forum_reply',NEW.author_id,NEW.id::text);
        ELSIF NEW.status='rejected' THEN
            PERFORM notice_enqueue('forum_rejected',NEW.author_id,NEW.id::text || ':' || NEW.revision,
                jsonb_build_object('topic',NEW.id,'reason',NEW.rejection_reason));
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER notice_forum_topic AFTER INSERT OR UPDATE OF status ON forum_topic
    FOR EACH ROW EXECUTE FUNCTION notice_forum_topic();

CREATE FUNCTION notice_public_name() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='UPDATE' AND OLD.status=NEW.status AND OLD.value=NEW.value THEN RETURN NEW; END IF;
    PERFORM notice_enqueue('name_review',NEW.account_id,NEW.source || ':' || extract(epoch FROM NEW.updated_at)::text);
    RETURN NEW;
END;
$$;
CREATE TRIGGER notice_public_name AFTER INSERT OR UPDATE OF status,value ON account_public_name
    FOR EACH ROW WHEN (NEW.status='pending') EXECUTE FUNCTION notice_public_name();

CREATE FUNCTION notice_account_deleted() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM account_notice_event WHERE account_id=NEW.id;
    DELETE FROM account_notification WHERE account_id=NEW.id;
    DELETE FROM account_notification_settings WHERE account_id=NEW.id;
    DELETE FROM account_learning_day WHERE account_id=NEW.id;
    RETURN NEW;
END;
$$;
CREATE TRIGGER notice_account_deleted AFTER UPDATE OF deleted_at ON learner_account
    FOR EACH ROW WHEN (OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL)
    EXECUTE FUNCTION notice_account_deleted();

-- Include practice already recorded today. Earlier days had no assigned goal.
WITH local_day AS (
    SELECT (now() AT TIME ZONE 'Europe/Kyiv')::date AS day
), first_answers AS (
    SELECT a.profile_id, a.question_id, min(a.answered_at) AS answered_at, d.day
    FROM local_day d JOIN learning_attempt a
        ON a.answered_at >= d.day::timestamp AT TIME ZONE 'Europe/Kyiv'
    JOIN learner_account l ON l.id=a.profile_id AND l.deleted_at IS NULL
    JOIN learning_run run ON run.id=a.run_id AND run.mode='practice'
    GROUP BY a.profile_id,a.question_id,d.day
), daily AS (
    INSERT INTO account_learning_day(account_id,local_day,goal,answered,completed_at)
    SELECT profile_id,day,10,count(*),(array_agg(answered_at ORDER BY answered_at))[10]
    FROM first_answers GROUP BY profile_id,day RETURNING account_id,local_day
)
INSERT INTO account_learning_day_question(account_id,local_day,question_id)
    SELECT profile_id,day,question_id FROM first_answers JOIN daily ON (account_id,local_day)=(profile_id,day);

COMMIT;
