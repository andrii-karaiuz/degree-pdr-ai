BEGIN;
-- The closing crossing/exception paragraphs belong to the markings they
-- explicitly mention, not to the preceding newly inserted marking 1.40.
CREATE OR REPLACE FUNCTION regulation_illustration_point_code(block_identity bigint) RETURNS text
LANGUAGE sql STABLE AS $$
 SELECT CASE WHEN section.number=34 AND target.kind='paragraph'
   AND parent_number.point_code='1.40' AND target.body ~ '[0-9]+\.[0-9]+'
   THEN (regexp_match(target.body,'[0-9]+(?:\.[0-9]+)+'))[1]
   ELSE coalesce(parent_number.point_code,section.number::text) || CASE
     WHEN starts_with(ltrim(target.body,'_ '),U&'\041F\0440\0438\043C\0456\0442\043A\0430.')
       OR last_number.number ~ '^[0-9]+(\.[0-9]+)+$' THEN '' ELSE coalesce(' '||last_number.number,'') END END
 FROM regulation_block target
 JOIN regulation_section section ON section.id=target.section_id
 LEFT JOIN LATERAL (
  SELECT number FROM regulation_block b WHERE b.section_id=target.section_id
   AND b.position<=target.position AND b.number IS NOT NULL AND b.kind<>'editorial'
   AND (section.number<>34 OR b.group_code IS NOT DISTINCT FROM target.group_code)
   ORDER BY b.position DESC LIMIT 1
 ) last_number ON true
 LEFT JOIN LATERAL (
  SELECT number || CASE WHEN section.number IN (33,34) THEN '' ELSE coalesce('-'||(regexp_match(body,
   '^[0-9]+(?:\.[0-9]+)+\s*[-–]\s*([0-9]+)(?![0-9.])'))[1],'') END AS point_code
  FROM regulation_block b WHERE b.section_id=target.section_id
   AND b.position<=target.position AND b.number ~ '^[0-9]+(\.[0-9]+)+$'
   AND (section.number<>34 OR b.group_code IS NOT DISTINCT FROM target.group_code)
   ORDER BY b.position DESC LIMIT 1
 ) parent_number ON true
 WHERE target.id=block_identity
$$;
COMMIT;
