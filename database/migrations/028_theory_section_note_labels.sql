BEGIN;
-- Unicode escapes keep the note marker independent of shell input encoding.
CREATE OR REPLACE FUNCTION regulation_illustration_point_code(block_identity bigint) RETURNS text
LANGUAGE sql STABLE AS $$
 SELECT coalesce(parent_number.point_code,section.number::text) || CASE
   WHEN starts_with(ltrim(target.body,'_ '),U&'\041F\0440\0438\043C\0456\0442\043A\0430.')
     OR last_number.number ~ '^[0-9]+(\.[0-9]+)+$' THEN '' ELSE coalesce(' '||last_number.number,'') END
 FROM regulation_block target
 JOIN regulation_section section ON section.id=target.section_id
 LEFT JOIN LATERAL (
  SELECT number FROM regulation_block b WHERE b.section_id=target.section_id
   AND b.position<=target.position AND b.number IS NOT NULL AND b.kind<>'editorial'
   ORDER BY b.position DESC LIMIT 1
 ) last_number ON true
 LEFT JOIN LATERAL (
  SELECT number || CASE WHEN section.number=33 THEN '' ELSE coalesce('-'||(regexp_match(body,
   '^[0-9]+(?:\.[0-9]+)+\s*[-–]\s*([0-9]+)(?![0-9.])'))[1],'') END AS point_code
  FROM regulation_block b WHERE b.section_id=target.section_id
   AND b.position<=target.position AND b.number ~ '^[0-9]+(\.[0-9]+)+$'
   ORDER BY b.position DESC LIMIT 1
 ) parent_number ON true
 WHERE target.id=block_identity
$$;
COMMIT;
