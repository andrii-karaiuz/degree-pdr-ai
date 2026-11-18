BEGIN;
-- Existing artwork only. Normative text and question tables are untouched.
CREATE TABLE regulation_illustration (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 revision_id bigint NOT NULL REFERENCES regulation_revision,
 block_id bigint NOT NULL,
 code text NOT NULL CHECK(length(trim(code))>0),
 point_code text NOT NULL,
 title text NOT NULL CHECK(length(trim(title))>0),
 source_url text NOT NULL CHECK(source_url LIKE 'https://%'),
 context_url text,
 copyright_holder text NOT NULL,
 usage_permission text NOT NULL,
 permission_url text,
 local_path text,
 status text NOT NULL CHECK(status IN ('approved','needs_permission','unavailable')),
 sha256 text CHECK(sha256 ~ '^[0-9a-f]{64}$'),
 width integer CHECK(width>0), height integer CHECK(height>0),
 body_sha256 text NOT NULL CHECK(body_sha256 ~ '^[0-9a-f]{64}$'),
 review_note text, reviewed_at timestamptz,
 imported_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY(block_id,revision_id) REFERENCES regulation_block(id,revision_id),
 UNIQUE(revision_id,code),
 CHECK(status<>'approved' OR (local_path IS NOT NULL AND sha256 IS NOT NULL AND width IS NOT NULL AND height IS NOT NULL
  AND reviewed_at IS NOT NULL AND coalesce(length(trim(review_note)),0)>0 AND length(trim(usage_permission))>0
  AND length(trim(copyright_holder))>0 AND permission_url IS NOT NULL AND permission_url LIKE 'https://%'))
);
CREATE INDEX regulation_illustration_block ON regulation_illustration(block_id,id);
CREATE FUNCTION validate_regulation_illustration() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE rule record;
BEGIN
 SELECT b.*,s.number AS section_number INTO rule FROM regulation_block b
 JOIN regulation_section s ON s.id=b.section_id WHERE b.id=NEW.block_id AND b.revision_id=NEW.revision_id;
 IF NOT FOUND OR rule.section_number<>1 OR rule.kind IN ('editorial','group','table')
   OR NEW.point_code IS DISTINCT FROM coalesce(rule.number,'1.10')
   OR NEW.body_sha256<>encode(sha256(convert_to(rule.body,'UTF8')),'hex') THEN
   RAISE EXCEPTION 'Illustration must match an exact chapter-1 rule and source fingerprint';
 END IF;
 IF TG_OP='UPDATE' AND OLD.status='approved' AND
   (to_jsonb(NEW)-'status') IS DISTINCT FROM (to_jsonb(OLD)-'status') THEN
   RAISE EXCEPTION 'Withdraw approval before changing an approved illustration';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER valid_regulation_illustration BEFORE INSERT OR UPDATE ON regulation_illustration
 FOR EACH ROW EXECUTE FUNCTION validate_regulation_illustration();
COMMIT;
