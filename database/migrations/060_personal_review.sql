BEGIN;

CREATE TABLE review_pilot_block (
    block_id bigint PRIMARY KEY REFERENCES regulation_block,
    title text NOT NULL,
    segment_id bigint REFERENCES video_segment
);

-- Keep pilot choice and corrections separate from the independently reviewed explanations.
CREATE TABLE review_pilot_link (
    block_id bigint NOT NULL REFERENCES review_pilot_block,
    question_id bigint NOT NULL REFERENCES learning_question_ref,
    status text NOT NULL CHECK(status IN ('verified','candidate','excluded')),
    kind text NOT NULL CHECK(kind IN ('primary','additional')),
    rationale text NOT NULL CHECK(length(btrim(rationale))>=12),
    question_sha256 text NOT NULL CHECK(question_sha256 ~ '^[a-f0-9]{64}$'),
    block_sha256 text NOT NULL CHECK(block_sha256 ~ '^[a-f0-9]{64}$'),
    reviewed_by uuid REFERENCES learner_account,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(block_id,question_id)
);
CREATE INDEX review_pilot_question ON review_pilot_link(question_id) WHERE status='verified';

INSERT INTO review_pilot_block(block_id,title,segment_id)
SELECT b.id,seed.title,video.id
FROM (VALUES ('n2028','2.2 · Проїзд без зупинки заборонено',108),
             ('n2043','3.4 · Рух з причепом заборонено',109),
             ('n2054','3.15 · Обмеження фактичної маси',NULL)) seed(locator,title,segment)
JOIN regulation_revision r ON r.is_current AND r.edition_date='2026-10-14'
JOIN regulation_section sec ON sec.revision_id=r.id AND sec.number=33
JOIN regulation_block b ON b.section_id=sec.id AND b.locator=seed.locator
LEFT JOIN regulation_video_segment map ON map.block_id=b.id AND map.segment_id=seed.segment
LEFT JOIN video_segment video ON video.id=map.segment_id AND video.review_status='verified';

INSERT INTO review_pilot_link(block_id,question_id,status,kind,rationale,question_sha256,block_sha256)
SELECT b.id,p.id,'verified',CASE WHEN m.priority=1 THEN 'primary' ELSE 'additional' END,
    proof.rationale,m.question_sha256,m.block_sha256
FROM (VALUES ('n2028',ARRAY[1360,1372,1373,1374,1376,1453]),
             ('n2043',ARRAY[1382,1383,1384,1927]),
             ('n2054',ARRAY[1332,1333,1891,1894,2261,2262])) seed(locator,questions)
JOIN regulation_block b ON b.locator=seed.locator
JOIN review_pilot_block pilot ON pilot.block_id=b.id
JOIN regulation_question m ON m.block_id=b.id AND m.revision_id=b.revision_id AND m.review_status='verified'
JOIN practice_question p ON p.id=m.question_id AND p.id=ANY(seed.questions)
JOIN question_rule_review proof ON proof.question_id=p.id AND proof.revision_id=b.revision_id
    AND proof.status='verified' AND proof.question_sha256=m.question_sha256
WHERE m.reviewed_at IS NOT NULL AND m.block_sha256=encode(sha256(convert_to(b.body,'UTF8')),'hex');

CREATE TABLE review_plan (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES learner_account,
    study_day date NOT NULL,
    block_id bigint NOT NULL REFERENCES review_pilot_block,
    reason text NOT NULL CHECK(reason IN ('new','mistakes','practice')),
    question_ids bigint[] NOT NULL CHECK(cardinality(question_ids) BETWEEN 1 AND 8),
    mistake_ids bigint[] NOT NULL CHECK(mistake_ids <@ question_ids),
    category_codes text[] NOT NULL,
    run_id uuid UNIQUE REFERENCES learning_run ON DELETE CASCADE,
    completed_at timestamptz,
    next_day date,
    outcome text CHECK(outcome IN ('passed','mistakes','incomplete')),
    UNIQUE(account_id,study_day,block_id)
);
CREATE TABLE review_schedule (
    account_id uuid NOT NULL REFERENCES learner_account,
    block_id bigint NOT NULL REFERENCES review_pilot_block,
    due_on date NOT NULL,
    step smallint NOT NULL CHECK(step BETWEEN -1 AND 4),
    PRIMARY KEY(account_id,block_id)
);

-- Profile deletion removes its associated plan state.
CREATE FUNCTION clear_deleted_review() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM review_plan WHERE account_id=NEW.id;
    DELETE FROM review_schedule WHERE account_id=NEW.id;
    RETURN NEW;
END;
$$;
CREATE TRIGGER clear_deleted_review AFTER UPDATE OF deleted_at ON learner_account
    FOR EACH ROW WHEN (OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL)
    EXECUTE FUNCTION clear_deleted_review();

COMMIT;
