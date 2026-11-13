-- Local verification only. No writes and no answer material in the output.
BEGIN READ ONLY;
SELECT 'practice' AS mode,count(*) AS questions,count(DISTINCT topic_id) AS topics FROM practice_question
UNION ALL
SELECT 'exam',count(*),count(DISTINCT topic_id) FROM active_question;

SELECT c.code,count(DISTINCT q.topic_id) AS topics,count(*) AS questions
FROM vehicle_category c JOIN practice_question q ON question_matches_categories(q.id,ARRAY[c.code])
GROUP BY c.code ORDER BY c.code;

SELECT t.code,count(*) AS questions FROM practice_question q JOIN topic t ON t.id=q.topic_id
GROUP BY t.code ORDER BY string_to_array(t.code,'.')::integer[];

SELECT r.source_key,r.payload->>'status' AS source_confirmation,
       r.verification->'answer'->>'review' AS answer_review,
       EXISTS(SELECT 1 FROM practice_question p WHERE p.source_key=r.source_key AND p.release_id=r.release_id) AS practice_allowed,
       EXISTS(SELECT 1 FROM active_question p WHERE p.source_key=r.source_key AND p.release_id=r.release_id) AS exam_allowed
FROM bank_record_review r WHERE r.source_key IN ('53:39','54:24');

SELECT id,count(*) FROM practice_question GROUP BY id HAVING count(*)>1;
SELECT release_id,source_key,count(*) FROM practice_question GROUP BY release_id,source_key HAVING count(*)>1;
COMMIT;
