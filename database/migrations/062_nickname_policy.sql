BEGIN;

CREATE OR REPLACE VIEW account_public_ranking AS
    SELECT a.id,m.value AS display_name,s.points,s.unique_questions,
        row_number() OVER(ORDER BY s.points DESC,a.created_at,a.id) AS position
    FROM learner_account a JOIN account_rating_totals s ON s.account_id=a.id
    JOIN account_public_name m ON m.account_id=a.id AND m.source=a.leaderboard_name_source
        AND m.status='approved' AND NOT m.requires_change AND btrim(m.value)<>''
        AND m.value=CASE WHEN a.leaderboard_name_source='name' THEN btrim(a.first_name||' '||a.last_name) ELSE a.nickname END
    WHERE a.leaderboard_visible AND a.role='learner' AND NOT a.is_test AND a.deleted_at IS NULL
        AND (a.blocked_until IS NULL OR a.blocked_until<=now())
        AND (a.ranking_hidden_until IS NULL OR a.ranking_hidden_until<=now()) AND s.points>0
        AND (a.leaderboard_name_source<>'nickname' OR (
            length(m.value) BETWEEN 4 AND 20 AND (m.value COLLATE "C") !~ '[^A-Za-z]'
        ))
        AND (a.leaderboard_name_source<>'name' OR (
            btrim(a.first_name)<>'' AND btrim(a.last_name)<>'' AND NOT EXISTS(
                SELECT 1 FROM (VALUES('first_name',a.first_name),('last_name',a.last_name),
                                    ('middle_name',a.middle_name)) AS field(source,value)
                WHERE field.value<>'' AND NOT EXISTS(
                    SELECT 1 FROM account_public_name n WHERE n.account_id=a.id AND n.source=field.source
                        AND n.value=field.value AND n.status='approved'
                )
            )
        ))
        AND m.value !~ '[<>@]' AND m.value !~* 'https?://|www[.]'
        AND length(regexp_replace(m.value,'[^0-9]','','g'))<7
        AND m.value !~* '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$';

COMMIT;
