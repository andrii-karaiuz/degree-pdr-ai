BEGIN;
ALTER TABLE school_activation_code ADD COLUMN encrypted_code text;
COMMIT;
