BEGIN;
-- Permission may be confirmed through a school without a public permission URL.
-- Retain local-file, integrity, author, permission and review evidence guards.
ALTER TABLE regulation_illustration DROP CONSTRAINT regulation_illustration_check;
ALTER TABLE regulation_illustration ADD CONSTRAINT regulation_illustration_check CHECK (
 status<>'approved' OR (
  local_path IS NOT NULL AND sha256 IS NOT NULL AND width IS NOT NULL AND height IS NOT NULL
  AND reviewed_at IS NOT NULL AND coalesce(length(trim(review_note)),0)>0
  AND length(trim(usage_permission))>0 AND length(trim(copyright_holder))>0
  AND (permission_url IS NULL OR permission_url LIKE 'https://%')
 ));
COMMIT;
