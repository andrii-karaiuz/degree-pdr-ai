BEGIN;

INSERT INTO review_pilot_block(block_id,title,segment_id)
SELECT b.id,seed.title,video.id
FROM (VALUES (7,'n311','Пункт 7.3 — Освітлення гужового воза',94),
             (8,'n332','Пункт 8.4 «а» — Попереджувальні знаки',105)) seed(section,locator,title,segment)
JOIN regulation_revision r ON r.is_current AND r.edition_date='2026-10-14'
JOIN regulation_section s ON s.revision_id=r.id AND s.number=seed.section
JOIN regulation_block b ON b.section_id=s.id AND b.locator=seed.locator
LEFT JOIN regulation_video_segment map ON map.block_id=b.id AND map.segment_id=seed.segment
LEFT JOIN video_segment video ON video.id=map.segment_id AND video.review_status='verified';

INSERT INTO review_pilot_link(block_id,question_id,status,kind,rationale,question_sha256,block_sha256)
SELECT b.id,q.id,'verified',CASE WHEN m.priority=1 THEN 'primary' ELSE 'additional' END,
    seed.rationale,m.question_sha256,m.block_sha256
FROM (VALUES ('n311',219,'Пункт 7.3 безпосередньо визначає, з якого боку воза встановлюють ліхтарі.'),
             ('n311',220,'Пункт 7.3 встановлює кольори, розташування й умови ввімкнення ліхтарів.'),
             ('n332',315,'Пункт 8.4 «а» визначає призначення попереджувальних знаків і дії водія біля небезпеки.'))
    seed(locator,question_id,rationale)
JOIN regulation_block b ON b.locator=seed.locator
JOIN review_pilot_block pilot ON pilot.block_id=b.id
JOIN regulation_question m ON m.block_id=b.id AND m.revision_id=b.revision_id AND m.review_status='verified'
JOIN practice_question q ON q.id=m.question_id AND q.id=seed.question_id
JOIN question_rule_review proof ON proof.question_id=q.id AND proof.revision_id=b.revision_id
    AND proof.status='verified' AND proof.question_sha256=m.question_sha256
WHERE m.reviewed_at IS NOT NULL AND m.block_sha256=encode(sha256(convert_to(b.body,'UTF8')),'hex');

INSERT INTO review_theory_seen(account_id,block_id)
SELECT p.profile_id,p.block_id
FROM regulation_progress p JOIN learner_account a ON a.id=p.profile_id AND a.deleted_at IS NULL
JOIN review_pilot_block b ON b.block_id=p.block_id
UNION
SELECT p.profile_id,p.block_id
FROM regulation_bookmark p JOIN learner_account a ON a.id=p.profile_id AND a.deleted_at IS NULL
JOIN review_pilot_block b ON b.block_id=p.block_id
ON CONFLICT DO NOTHING;

COMMIT;
