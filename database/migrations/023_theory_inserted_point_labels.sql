BEGIN;
-- The imported number column deliberately remains untouched. Inserted points
-- such as 2.4-1 are recovered from their official body for illustration labels.
CREATE OR REPLACE FUNCTION regulation_illustration_point_code(block_identity bigint) RETURNS text
LANGUAGE sql STABLE AS $$
 SELECT CASE WHEN last_number.number ~ '^[0-9]+(\.[0-9]+)+$' THEN
                    parsed.parts[1] || CASE WHEN parsed.parts[2] IS NULL THEN '' ELSE '-'||parsed.parts[2] END
             ELSE parsed.parts[1] || CASE WHEN parsed.parts[2] IS NULL THEN '' ELSE '-'||parsed.parts[2] END || ' ' || last_number.number END
 FROM regulation_block target
 LEFT JOIN LATERAL (
  SELECT number FROM regulation_block b WHERE b.section_id=target.section_id
   AND b.position<=target.position AND b.number IS NOT NULL AND b.kind<>'editorial'
   ORDER BY b.position DESC LIMIT 1
 ) last_number ON true
 LEFT JOIN LATERAL (
  SELECT body FROM regulation_block b WHERE b.section_id=target.section_id
   AND b.position<=target.position AND b.number ~ '^[0-9]+(\.[0-9]+)+$'
   ORDER BY b.position DESC LIMIT 1
 ) parent_number ON true
 LEFT JOIN LATERAL (SELECT regexp_match(parent_number.body,
  '^([0-9]+(?:\.[0-9]+)+)(?:\s*[-–]\s*([0-9]+))?\s*\.') AS parts) parsed ON true
 WHERE target.id=block_identity
$$;
COMMIT;
