BEGIN;
-- Existing rows, including every explicitly saved false, remain unchanged.
ALTER TABLE user_preference ALTER COLUMN auto_advance SET DEFAULT true;
COMMIT;
