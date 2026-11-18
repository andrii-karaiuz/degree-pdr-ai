BEGIN;
CREATE TABLE regulation_revision (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 document_code text NOT NULL,
 edition_date date NOT NULL,
 source_url text NOT NULL,
 source_sha256 text NOT NULL CHECK(source_sha256 ~ '^[0-9a-f]{64}$'),
 retrieved_at timestamptz NOT NULL,
 rights_note text NOT NULL,
 publication_note text NOT NULL,
 is_current boolean NOT NULL DEFAULT false,
 UNIQUE(document_code,edition_date)
);
CREATE UNIQUE INDEX current_regulation_revision ON regulation_revision(document_code) WHERE is_current;
CREATE TABLE regulation_section (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 revision_id bigint NOT NULL REFERENCES regulation_revision,
 number integer NOT NULL CHECK(number BETWEEN 1 AND 34),
 title text NOT NULL,
 UNIQUE(revision_id,number), UNIQUE(id,revision_id)
);
CREATE TABLE regulation_group (
 section_id bigint NOT NULL REFERENCES regulation_section,
 code text NOT NULL,
 title text NOT NULL,
 PRIMARY KEY(section_id,code)
);
CREATE TABLE regulation_block (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 revision_id bigint NOT NULL,
 section_id bigint NOT NULL,
 position integer NOT NULL CHECK(position>0),
 locator text NOT NULL,
 source_anchor text,
 number text,
 group_code text,
 kind text NOT NULL CHECK(kind IN ('clause','paragraph','editorial','group','table')),
 body text NOT NULL CHECK(length(trim(body))>0),
 cells jsonb,
 FOREIGN KEY(section_id,revision_id) REFERENCES regulation_section(id,revision_id),
 FOREIGN KEY(section_id,group_code) REFERENCES regulation_group(section_id,code),
 UNIQUE(revision_id,locator), UNIQUE(section_id,position), UNIQUE(id,revision_id)
);
CREATE INDEX regulation_block_number ON regulation_block(section_id,number);
CREATE TABLE regulation_bookmark (
 profile_id uuid REFERENCES anonymous_profile,
 block_id bigint REFERENCES regulation_block,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(profile_id,block_id)
);
CREATE TABLE regulation_progress (
 profile_id uuid REFERENCES anonymous_profile,
 revision_id bigint REFERENCES regulation_revision,
 block_id bigint NOT NULL,
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY(block_id,revision_id) REFERENCES regulation_block(id,revision_id),
 PRIMARY KEY(profile_id,revision_id)
);
CREATE TABLE regulation_preference (
 profile_id uuid PRIMARY KEY REFERENCES anonymous_profile,
 font_size integer NOT NULL CHECK(font_size BETWEEN 14 AND 28)
);
ALTER TABLE video_lecture ADD COLUMN description text NOT NULL DEFAULT '',
 ADD COLUMN duration_seconds integer CHECK(duration_seconds>0),
 ADD COLUMN thumbnail_url text,
 ADD COLUMN metadata_status text NOT NULL DEFAULT 'needs_review' CHECK(metadata_status IN ('youtube','needs_review')),
 ADD COLUMN embedding_status text NOT NULL DEFAULT 'unknown' CHECK(embedding_status IN ('allowed','blocked','unknown')),
 ADD COLUMN metadata_evidence jsonb NOT NULL DEFAULT '{}'::jsonb;
CREATE TABLE lecture_regulation (
 video_id bigint REFERENCES video_lecture,
 section_id bigint REFERENCES regulation_section,
 group_code text NOT NULL DEFAULT '',
 status text NOT NULL CHECK(status IN ('declared_title','content_reviewed')),
 evidence jsonb NOT NULL,
 PRIMARY KEY(video_id,section_id,group_code)
);
ALTER TABLE video_segment ADD COLUMN review_status text NOT NULL DEFAULT 'needs_review'
 CHECK(review_status IN ('needs_review','verified')),
 ADD COLUMN evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
 ADD COLUMN updated_at timestamptz NOT NULL DEFAULT clock_timestamp();
CREATE TABLE regulation_video_segment (
 block_id bigint REFERENCES regulation_block,
 segment_id bigint REFERENCES video_segment,
 PRIMARY KEY(block_id,segment_id)
);
CREATE TABLE regulation_question (
 question_id bigint REFERENCES learning_question_ref(question_id),
 block_id bigint REFERENCES regulation_block,
 review_status text NOT NULL CHECK(review_status IN ('needs_review','verified')),
 evidence jsonb NOT NULL,
 PRIMARY KEY(question_id,block_id)
);
COMMIT;
