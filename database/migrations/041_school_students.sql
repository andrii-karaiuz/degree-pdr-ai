BEGIN;
CREATE TABLE school_student (
    number bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    account_id uuid UNIQUE REFERENCES learner_account(id),
    full_name text NOT NULL DEFAULT '' CHECK (length(full_name) <= 160),
    purchased_on date,
    created_at timestamptz DEFAULT now(),
    activated_at timestamptz,
    previous_until timestamptz,
    merged_into bigint REFERENCES school_student(number),
    CHECK (merged_into IS NULL OR account_id IS NULL)
);
ALTER TABLE school_activation_code ADD COLUMN student_number bigint REFERENCES school_student(number);
ALTER TABLE school_activation_code ADD COLUMN original_student_number bigint REFERENCES school_student(number);
ALTER TABLE school_activation_code ADD COLUMN legacy_expired boolean NOT NULL DEFAULT false;
UPDATE school_activation_code SET legacy_expired=true
WHERE expires_at <= now() AND redeemed_by IS NULL AND revoked_at IS NULL;

DO $$
DECLARE
    old_code record;
    student bigint;
BEGIN
    FOR old_code IN SELECT id, issued_at, redeemed_by, redeemed_at
        FROM school_activation_code ORDER BY issued_at, id
    LOOP
        SELECT number INTO student FROM school_student WHERE account_id=old_code.redeemed_by;
        IF student IS NULL THEN
            INSERT INTO school_student(account_id, created_at, activated_at)
                VALUES(old_code.redeemed_by, old_code.issued_at, old_code.redeemed_at)
                RETURNING number INTO student;
        ELSIF old_code.redeemed_at IS NOT NULL THEN
            UPDATE school_student SET activated_at=greatest(activated_at,old_code.redeemed_at) WHERE number=student;
        END IF;
        UPDATE school_activation_code SET student_number=student, original_student_number=student WHERE id=old_code.id;
    END LOOP;
END $$;
ALTER TABLE school_activation_code ALTER COLUMN student_number SET NOT NULL;
ALTER TABLE school_activation_code ALTER COLUMN original_student_number SET NOT NULL;
CREATE INDEX school_activation_code_student ON school_activation_code(student_number, issued_at DESC, id);
CREATE INDEX school_student_purchased ON school_student(purchased_on) WHERE merged_into IS NULL;

-- Preserve old dates for audit. Already expired access stays inactive.
INSERT INTO school_student(account_id,created_at)
    SELECT id,NULL FROM learner_account WHERE school_access ON CONFLICT(account_id) DO NOTHING;
UPDATE school_student s SET previous_until=a.school_until
    FROM learner_account a WHERE a.id=s.account_id AND a.school_until IS NOT NULL;
UPDATE learner_account SET school_until=NULL WHERE school_access AND school_until>now();

-- signed_in_at changes on every sign-in. For old slots only the third-device
-- event reliably identifies when the slot was connected.
ALTER TABLE account_device ADD COLUMN trusted_since timestamptz;
UPDATE account_device d SET trusted_since=e.created_at FROM account_admin_event e
    WHERE e.device_id=d.id AND d.slot IS NOT NULL;
ALTER TABLE account_audit ADD COLUMN reason text, ADD COLUMN affected_accounts integer,
    ADD COLUMN affected_devices integer;

CREATE VIEW school_student_overview AS
SELECT s.*, e.subject AS email, 
    CASE WHEN a.school_access AND (a.school_until IS NULL OR a.school_until>now()) THEN 'active'
         WHEN s.account_id IS NOT NULL OR c.revoked_at IS NOT NULL THEN 'revoked'
         WHEN c.legacy_expired THEN 'expired'
         ELSE 'pending' END AS status,
    coalesce(d.device_count,0) AS device_count
FROM school_student s
LEFT JOIN learner_account a ON a.id=s.account_id
LEFT JOIN account_identity e ON e.account_id=s.account_id AND e.provider='email'
LEFT JOIN LATERAL (
    SELECT revoked_at,legacy_expired FROM school_activation_code
    WHERE student_number=s.number ORDER BY issued_at DESC,id DESC LIMIT 1
) c ON s.account_id IS NULL
LEFT JOIN LATERAL (
    SELECT count(*)::integer AS device_count FROM account_device WHERE account_id=s.account_id AND slot IS NOT NULL
) d ON s.account_id IS NOT NULL
WHERE s.merged_into IS NULL;
COMMIT;
