BEGIN;

ALTER TABLE learning_interaction ADD COLUMN image_media_id bigint REFERENCES media_asset;
ALTER TABLE learning_interaction ADD CHECK (image_media_id IS NULL OR kind='image');

COMMIT;
