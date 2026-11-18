BEGIN;
-- Extend the existing illustration table and exact-block guard to sections 1–11.
ALTER TABLE regulation_illustration DROP CONSTRAINT regulation_illustration_status_check;
ALTER TABLE regulation_illustration ADD CONSTRAINT regulation_illustration_status_check
 CHECK(status IN ('approved','needs_permission','unavailable','conflict'));

CREATE FUNCTION regulation_illustration_point_code(block_identity bigint) RETURNS text
LANGUAGE sql STABLE AS $$
 SELECT CASE WHEN last_number.number ~ '^[0-9]+(\.[0-9]+)+$' THEN last_number.number
             ELSE parent_number.number || ' ' || last_number.number END
 FROM regulation_block target
 LEFT JOIN LATERAL (
  SELECT number FROM regulation_block b WHERE b.section_id=target.section_id
   AND b.position<=target.position AND b.number IS NOT NULL AND b.kind<>'editorial'
   ORDER BY b.position DESC LIMIT 1
 ) last_number ON true
 LEFT JOIN LATERAL (
  SELECT number FROM regulation_block b WHERE b.section_id=target.section_id
   AND b.position<=target.position AND b.number ~ '^[0-9]+(\.[0-9]+)+$'
   ORDER BY b.position DESC LIMIT 1
 ) parent_number ON true
 WHERE target.id=block_identity
$$;

CREATE OR REPLACE FUNCTION validate_regulation_illustration() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE rule record;
BEGIN
 SELECT b.*,s.number AS section_number INTO rule FROM regulation_block b
 JOIN regulation_section s ON s.id=b.section_id WHERE b.id=NEW.block_id AND b.revision_id=NEW.revision_id;
 IF NOT FOUND OR rule.section_number NOT BETWEEN 1 AND 11 OR rule.kind IN ('editorial','group','table')
   OR NEW.point_code IS DISTINCT FROM regulation_illustration_point_code(NEW.block_id)
   OR NEW.body_sha256<>encode(sha256(convert_to(rule.body,'UTF8')),'hex') THEN
   RAISE EXCEPTION 'Illustration must match an exact section 1–11 rule, subpoint and source fingerprint';
 END IF;
 IF TG_OP='UPDATE' AND OLD.status='approved' AND
   (to_jsonb(NEW)-'status') IS DISTINCT FROM (to_jsonb(OLD)-'status') THEN
   RAISE EXCEPTION 'Withdraw approval before changing an approved illustration';
 END IF;
 RETURN NEW;
END $$;
COMMIT;
