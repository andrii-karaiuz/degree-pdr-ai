BEGIN;
-- Staging only: no MP4 upload, transcription or automatic publication occurs.
CREATE TABLE lecture_transcription (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 video_id bigint NOT NULL REFERENCES video_lecture,
 source_sha256 text NOT NULL CHECK(source_sha256 ~ '^[0-9a-f]{64}$'),
 engine text NOT NULL CHECK(engine IN ('whisper','faster-whisper','manual')),
 model_name text NOT NULL,
 language text,
 status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','processing','ready','failed')),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(video_id,source_sha256,engine,model_name)
);
CREATE TABLE lecture_transcript_chunk (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 transcription_id bigint NOT NULL REFERENCES lecture_transcription,
 position integer NOT NULL CHECK(position>0),
 start_ms bigint NOT NULL CHECK(start_ms>=0),
 end_ms bigint NOT NULL CHECK(end_ms>start_ms),
 body text NOT NULL CHECK(length(trim(body))>0),
 UNIQUE(transcription_id,position)
);
CREATE TABLE lecture_rule_candidate (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 chunk_id bigint NOT NULL REFERENCES lecture_transcript_chunk,
 block_id bigint NOT NULL REFERENCES regulation_block,
 evidence jsonb NOT NULL,
 status text NOT NULL DEFAULT 'needs_review' CHECK(status IN ('needs_review','approved','rejected')),
 reviewer_note text,
 reviewed_at timestamptz,
 published_segment_id bigint REFERENCES video_segment,
 CHECK(status='needs_review' OR (reviewed_at IS NOT NULL AND length(trim(reviewer_note))>0)),
 CHECK(published_segment_id IS NULL OR status='approved'),
 UNIQUE(chunk_id,block_id)
);
COMMIT;
