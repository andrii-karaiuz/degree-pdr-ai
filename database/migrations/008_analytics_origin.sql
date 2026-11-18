BEGIN;
-- Historical activity includes automated checks; do not relabel it as users.
ALTER TABLE learning_run ADD COLUMN analytics_origin text NOT NULL DEFAULT 'unclassified'
    CHECK(analytics_origin IN ('unclassified','learner','test'));
CREATE INDEX learning_run_analytics_origin ON learning_run(id) WHERE analytics_origin='learner' AND mode='practice';
COMMIT;
