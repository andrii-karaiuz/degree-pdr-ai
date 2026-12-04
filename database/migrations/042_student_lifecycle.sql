BEGIN;
ALTER TABLE school_student ADD COLUMN created_by uuid REFERENCES learner_account(id);
ALTER TABLE school_student ADD COLUMN archived_at timestamptz;
ALTER TABLE school_student ADD COLUMN deleted_at timestamptz;
ALTER TABLE school_student ADD CONSTRAINT school_student_deleted_unlinked
    CHECK (deleted_at IS NULL OR (account_id IS NULL AND activated_at IS NULL));
UPDATE school_student s SET created_by=c.issued_by
    FROM (SELECT DISTINCT ON (original_student_number) original_student_number,issued_by
          FROM school_activation_code ORDER BY original_student_number,issued_at,id) c
    WHERE c.original_student_number=s.number;
ALTER TABLE account_audit ADD COLUMN student_number bigint REFERENCES school_student(number);
ALTER TABLE account_audit ADD COLUMN actor_email text;
ALTER TABLE account_audit ADD COLUMN details jsonb NOT NULL DEFAULT '{}'::jsonb;
UPDATE account_audit l SET actor_email=i.subject
    FROM account_identity i WHERE i.account_id=l.actor_id AND i.provider='email';
UPDATE account_audit l SET student_number=s.number FROM school_student s
    WHERE s.account_id=l.target_id;
UPDATE account_audit l SET student_number=c.student_number FROM school_activation_code c
    WHERE c.id=l.object_id AND l.student_number IS NULL;

CREATE OR REPLACE VIEW school_student_overview AS
SELECT s.number,s.account_id,s.full_name,s.purchased_on,s.created_at,s.activated_at,s.previous_until,s.merged_into,
    e.subject AS email,
    CASE WHEN a.school_access AND (a.school_until IS NULL OR a.school_until>now()) THEN 'active'
         WHEN s.account_id IS NOT NULL OR c.revoked_at IS NOT NULL THEN 'revoked'
         WHEN c.legacy_expired THEN 'expired'
         ELSE 'pending' END AS status,
    coalesce(d.device_count,0) AS device_count,
    s.created_by,s.archived_at,s.deleted_at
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
WHERE s.merged_into IS NULL AND s.deleted_at IS NULL;
CREATE INDEX school_student_active_list ON school_student(number)
    WHERE archived_at IS NULL AND deleted_at IS NULL AND merged_into IS NULL;
COMMIT;
