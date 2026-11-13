BEGIN;
-- A release-level QC decision permits general practice without pretending that
-- unsampled text, options, images or unassigned categories were visually read.
-- The adapter replays source-proven repairs and verifies all evidence before import.
-- Answer verification remains individual and external answers remain inactive.
CREATE OR REPLACE FUNCTION bank_checks_ready(checks jsonb) RETURNS boolean
LANGUAGE sql IMMUTABLE STRICT AS $$
 SELECT bool_and(coalesce(
   checks->component->>'automatic' = 'passed' AND (
     checks->component->>'review' = 'verified' OR (
       component <> 'answer' AND checks->component->>'review' = 'qa_accepted' AND
       checks->'_quality_policy'->>'id' = 'source-bound-stratified-qc/1' AND
       checks->'_quality_policy'->>'scope' = 'general_practice' AND
       jsonb_typeof(checks->'_quality_policy'->'sample_size') = 'number' AND
       checks->'_quality_policy'->>'sample_size' ~ '^[0-9]+$' AND
       checks->'_quality_policy'->'sample_size' >= '150'::jsonb AND
       checks->'_quality_policy'->>'unresolved_content' = '0' AND
       checks->'_quality_policy'->'source_bound' = 'true'::jsonb
     )), false))
 FROM unnest(ARRAY['answer','text','options','category','images']) AS component
$$;
COMMIT;
