BEGIN;
-- Some official headings (e.g. 10.4) omit a trailing dot. Use the existing
-- parsed number and inspect the body only for inserted-point suffixes.
CREATE OR REPLACE FUNCTION regulation_illustration_point_code(block_identity bigint) RETURNS text
LANGUAGE sql STABLE AS $$
 SELECT parent_number.point_code || CASE WHEN last_number.number ~ '^[0-9]+(\.[0-9]+)+$'
    THEN '' ELSE ' '||last_number.number END
 FROM regulation_block target
 LEFT JOIN LATERAL (
  SELECT number FROM regulation_block b WHERE b.section_id=target.section_id
   AND b.position<=target.position AND b.number IS NOT NULL AND b.kind<>'editorial'
   ORDER BY b.position DESC LIMIT 1
 ) last_number ON true
 LEFT JOIN LATERAL (
  SELECT number || coalesce('-'||(regexp_match(body,
   '^[0-9]+(?:\.[0-9]+)+\s*[-–]\s*([0-9]+)'))[1],'') AS point_code
  FROM regulation_block b WHERE b.section_id=target.section_id
   AND b.position<=target.position AND b.number ~ '^[0-9]+(\.[0-9]+)+$'
   ORDER BY b.position DESC LIMIT 1
 ) parent_number ON true
 WHERE target.id=block_identity
$$;
COMMIT;
