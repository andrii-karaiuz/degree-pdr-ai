BEGIN;

CREATE TABLE review_theory_seen (
    account_id uuid NOT NULL REFERENCES learner_account,
    block_id bigint NOT NULL REFERENCES review_pilot_block,
    PRIMARY KEY(account_id,block_id)
);

INSERT INTO review_theory_seen(account_id,block_id)
SELECT p.profile_id,p.block_id
FROM regulation_progress p JOIN learner_account a ON a.id=p.profile_id AND a.deleted_at IS NULL
JOIN review_pilot_block b ON b.block_id=p.block_id
UNION
SELECT p.profile_id,p.block_id
FROM regulation_bookmark p JOIN learner_account a ON a.id=p.profile_id AND a.deleted_at IS NULL
JOIN review_pilot_block b ON b.block_id=p.block_id;

CREATE FUNCTION remember_review_theory() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO review_theory_seen(account_id,block_id)
    SELECT a.id,b.block_id FROM learner_account a JOIN review_pilot_block b ON b.block_id=NEW.block_id
    WHERE a.id=NEW.profile_id AND a.deleted_at IS NULL ON CONFLICT DO NOTHING;
    RETURN NEW;
END;
$$;
CREATE TRIGGER remember_review_reading AFTER INSERT OR UPDATE OF block_id ON regulation_progress
    FOR EACH ROW EXECUTE FUNCTION remember_review_theory();
CREATE TRIGGER remember_review_bookmark AFTER INSERT ON regulation_bookmark
    FOR EACH ROW EXECUTE FUNCTION remember_review_theory();

CREATE OR REPLACE FUNCTION clear_deleted_review() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM review_plan WHERE account_id=NEW.id;
    DELETE FROM review_schedule WHERE account_id=NEW.id;
    DELETE FROM review_theory_seen WHERE account_id=NEW.id;
    RETURN NEW;
END;
$$;

COMMIT;
