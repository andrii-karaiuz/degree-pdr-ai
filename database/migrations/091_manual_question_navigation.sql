BEGIN;

-- Lock the same profile rows as the preference API before changing saved values.
WITH cohort AS MATERIALIZED (
    SELECT profile.id
    FROM anonymous_profile profile
    JOIN study_pilot_participant participant ON participant.account_id=profile.id
    WHERE participant.alias IN (SELECT 'test' || n FROM generate_series(1,18) AS n)
    ORDER BY profile.id
    FOR UPDATE OF profile
)
INSERT INTO user_preference(profile_id,auto_advance)
SELECT id,false FROM cohort
ON CONFLICT (profile_id) DO UPDATE SET
    auto_advance=excluded.auto_advance,
    revision=user_preference.revision+1,
    updated_at=clock_timestamp()
WHERE user_preference.auto_advance;

ALTER TABLE user_preference ALTER COLUMN auto_advance SET DEFAULT false;

COMMIT;
