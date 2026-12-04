BEGIN;

UPDATE forum_topic
SET answer=replace(answer, 'Якщо онлайн-запису немає,',
        '[Якщо не записувалися онлайн](#parameters/forum/67351000-57a1-4aa0-9000-000000000001),'),
    updated_at=now(),
    revision=revision+1
WHERE id='67351000-57a1-4aa0-9000-000000000002'
  AND kind='faq'
  AND strpos(answer, 'Якщо онлайн-запису немає,')>0;

COMMIT;
