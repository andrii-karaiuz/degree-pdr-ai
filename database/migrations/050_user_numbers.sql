BEGIN;

ALTER TABLE learner_account ADD COLUMN user_number bigint;

WITH numbered AS (
    SELECT id, row_number() OVER (ORDER BY created_at, id) AS user_number
    FROM learner_account
)
UPDATE learner_account a
SET user_number=n.user_number
FROM numbered n
WHERE a.id=n.id;

ALTER TABLE learner_account ALTER COLUMN user_number SET NOT NULL;
ALTER TABLE learner_account ALTER COLUMN user_number ADD GENERATED ALWAYS AS IDENTITY;
ALTER TABLE learner_account ADD CONSTRAINT learner_account_user_number_key UNIQUE (user_number);

SELECT setval(pg_get_serial_sequence('learner_account','user_number'),
              coalesce(max(user_number),0)+1,false)
FROM learner_account;

CREATE FUNCTION preserve_learner_user_number() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.user_number IS DISTINCT FROM OLD.user_number THEN
        RAISE EXCEPTION 'The user number is permanent';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER learner_account_user_number_immutable
BEFORE UPDATE OF user_number ON learner_account
FOR EACH ROW EXECUTE FUNCTION preserve_learner_user_number();

COMMIT;
