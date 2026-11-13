-- Read-only checks. Run through local_postgres.py against the owned project DB.
BEGIN READ ONLY;
SELECT current_database() AS database,current_user AS role,inet_server_addr() AS host,inet_server_port() AS port;

SELECT 'active_question' AS relation,count(*) AS rows FROM active_question
UNION ALL SELECT 'question',count(*) FROM question
UNION ALL SELECT 'bank_record_review',count(*) FROM bank_record_review
UNION ALL SELECT 'answer_option',count(*) FROM answer_option
UNION ALL SELECT 'topic',count(*) FROM topic
UNION ALL SELECT 'media_asset',count(*) FROM media_asset
UNION ALL SELECT 'question_media',count(*) FROM question_media;

SELECT t.code,
 (SELECT count(*) FROM bank_record_review r
  WHERE r.release_id=t.release_id AND r.payload->>'topic_code'=t.code) AS total,
 (SELECT count(*) FROM active_question q WHERE q.topic_id=t.id) AS active,
 (SELECT count(*) FROM bank_record_review r
  WHERE r.release_id=t.release_id AND r.payload->>'topic_code'=t.code AND NOT r.ready_for_use) AS inactive
FROM topic t ORDER BY string_to_array(t.code,'.')::integer[];

SELECT source_key,payload->>'status' AS answer_status,
 verification->'answer'->>'review' AS answer_review,ready_for_use,question_id
FROM bank_record_review WHERE NOT ready_for_use ORDER BY source_key;

SELECT count(*) AS invalid_options FROM (
 SELECT q.id,count(o.ordinal) AS n,min(o.ordinal) AS lo,max(o.ordinal) AS hi,
        count(*) FILTER(WHERE o.is_correct) AS correct
 FROM question q LEFT JOIN answer_option o ON o.question_id=q.id GROUP BY q.id
 HAVING count(o.ordinal) NOT BETWEEN 2 AND 5 OR min(o.ordinal)<>1
     OR max(o.ordinal)<>count(o.ordinal) OR count(*) FILTER(WHERE o.is_correct)<>1
) issues;

SELECT count(*) AS orphan_or_cross_release_images
FROM question_media qm
LEFT JOIN question q ON q.id=qm.question_id AND q.release_id=qm.release_id
LEFT JOIN media_asset m ON m.id=qm.media_id AND m.release_id=qm.release_id
WHERE q.id IS NULL OR m.id IS NULL;

SELECT count(*) AS duplicate_identities FROM (
 SELECT release_id,source_key FROM question
 GROUP BY release_id,source_key HAVING count(*)>1
) duplicates;

SELECT name,sha256,applied_at FROM bank_schema_migration ORDER BY name;
SELECT release_id,counts,imported_at FROM bank_ingest_run ORDER BY id;
COMMIT;
