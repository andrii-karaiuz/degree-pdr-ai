BEGIN;

-- Keep the decisions made in the existing editor, while accepting any rule.
ALTER TABLE review_pilot_link
    DROP CONSTRAINT review_pilot_link_block_id_fkey,
    ADD FOREIGN KEY (block_id) REFERENCES regulation_block(id);

ALTER TABLE review_lesson
    ADD COLUMN material_revision_id bigint REFERENCES regulation_revision(id);

-- Automatic proposals have no publication status or learning eligibility.
CREATE TABLE review_mapping_candidate (
    question_id bigint NOT NULL REFERENCES learning_question_ref,
    block_id bigint NOT NULL,
    revision_id bigint NOT NULL,
    question_sha256 text NOT NULL CHECK(question_sha256 ~ '^[0-9a-f]{64}$'),
    block_sha256 text NOT NULL CHECK(block_sha256 ~ '^[0-9a-f]{64}$'),
    rank smallint NOT NULL CHECK(rank BETWEEN 1 AND 3),
    method text NOT NULL,
    signals jsonb NOT NULL CHECK(jsonb_typeof(signals)='object'),
    PRIMARY KEY(question_id,block_id),
    UNIQUE(question_id,revision_id,rank),
    FOREIGN KEY(block_id,revision_id) REFERENCES regulation_block(id,revision_id)
);

COMMIT;
