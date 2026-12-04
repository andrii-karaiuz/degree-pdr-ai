BEGIN;

-- Keep the 54 original assignment slots and all historical runs intact.
CREATE TABLE study_pilot_fixed_topic (
    code text PRIMARY KEY,
    topic_id bigint NOT NULL REFERENCES topic,
    assignment_topic_code text NOT NULL UNIQUE CHECK(assignment_topic_code IN ('8.2','2','33.2')),
    question_ids bigint[] NOT NULL CHECK(cardinality(question_ids)=15),
    source_keys text[] NOT NULL CHECK(cardinality(source_keys)=15),
    question_sha256 text[] NOT NULL CHECK(cardinality(question_sha256)=15)
);

CREATE VIEW study_pilot_fixed_assignment AS
    SELECT a.account_id,f.code AS topic_code,a.topic_code AS assignment_topic_code,
        a.position,a.assigned,t.title,t.id AS topic_id,
        split_part(f.code,'.',1)::integer AS section_number
    FROM study_pilot_assignment a JOIN study_pilot_fixed_topic f ON f.assignment_topic_code=a.topic_code
    JOIN topic t ON t.id=f.topic_id;

ALTER TABLE study_pilot_run ADD COLUMN assignment_topic_code text;
UPDATE study_pilot_run SET assignment_topic_code=topic_code;
ALTER TABLE study_pilot_run ALTER COLUMN assignment_topic_code SET NOT NULL;
ALTER TABLE study_pilot_run DROP CONSTRAINT study_pilot_run_account_id_topic_code_fkey;
ALTER TABLE study_pilot_run ADD FOREIGN KEY(account_id,assignment_topic_code)
    REFERENCES study_pilot_assignment(account_id,topic_code);
ALTER TABLE study_pilot_run DROP CONSTRAINT study_pilot_run_check;
ALTER TABLE study_pilot_run ADD CONSTRAINT study_pilot_run_protocol_check CHECK (
    protocol_version='pilot-18-v1' OR
    (protocol_version IN ('pilot-18-v2','pilot-18-v3') AND phase IN ('baseline','review'))
);
ALTER TABLE study_pilot_run ADD CONSTRAINT study_pilot_run_assignment_check CHECK (
    assignment_topic_code=CASE WHEN protocol_version='pilot-18-v3' AND topic_code='1' THEN '8.2' ELSE topic_code END
);

ALTER TABLE study_pilot_full_review ADD COLUMN protocol_version text NOT NULL DEFAULT 'pilot-18-v2';
ALTER TABLE study_pilot_full_review ADD COLUMN assignment_topic_code text;
UPDATE study_pilot_full_review SET assignment_topic_code=topic_code;
ALTER TABLE study_pilot_full_review ALTER COLUMN assignment_topic_code SET NOT NULL;
ALTER TABLE study_pilot_full_review DROP CONSTRAINT study_pilot_full_review_pkey;
ALTER TABLE study_pilot_full_review ADD PRIMARY KEY(account_id,topic_code,protocol_version);
ALTER TABLE study_pilot_full_review DROP CONSTRAINT study_pilot_full_review_account_id_topic_code_fkey;
ALTER TABLE study_pilot_full_review ADD FOREIGN KEY(account_id,assignment_topic_code)
    REFERENCES study_pilot_assignment(account_id,topic_code);
ALTER TABLE study_pilot_full_review ADD CHECK(protocol_version IN ('pilot-18-v2','pilot-18-v3'));
ALTER TABLE study_pilot_full_review ADD CHECK (
    assignment_topic_code=CASE WHEN protocol_version='pilot-18-v3' AND topic_code='1' THEN '8.2' ELSE topic_code END
);

CREATE OR REPLACE VIEW study_pilot_lesson_link AS
    SELECT lesson_id,'pilot-18-v1'::text AS protocol_version FROM study_pilot_assignment WHERE lesson_id IS NOT NULL
    UNION ALL SELECT lesson_id,protocol_version FROM study_pilot_full_review;

INSERT INTO study_pilot_fixed_topic(code,topic_id,assignment_topic_code,question_ids,source_keys,question_sha256)
SELECT seed.* FROM (VALUES
('1',66,'8.2',ARRAY[26,28,33,38,42,43,50,51,55,64,65,66,71,95,99]::bigint[],ARRAY['1:6','1:8','1:13','1:18','1:22','1:23','1:30','1:31','1:35','1:44','1:45','1:46','1:51','1:75','1:79']::text[],ARRAY['d22226b19730d6bae232abfd0442e25121970879f5781b89f86366dfadb90bed','a58172a696c97b7d9f2d91865f09fed44deb3615668023c5de3d1e82153d7621','f2545525e9c039279f70f620ca42312138682875136ddfcd2a7e9a1cbb3ad1ec','3b77dfcd22caef45a982c63fe5bc90438dd503a0d7958cf237b6a0481ed39958','af9cc3b0b772c1d86858a54ea9d7395b99e5b842cd5cd3eee33553644013ea11','07d07adae6335fe2691d86bd781a0c1c5d35e011c656356d826db7e279c3286a','50931a49583a30b672ff78b202cb1d3103ff474d18cff9d0436d3db9570b02a6','68887bf028c5146847082a960fc79c4344dacb5650cfb2a4e902d0b14922bef7','100898791c449119e33f3e05337af460dd51f2ce1ad3a66cf38cf906ca49b44c','6e0f95beaf2361c2b3d3373a9e2271a7f105816e91a9ca0c035408bbb6d9d249','339d54a09e31d951cb728354a359520f9e8ab6f7cb61085ebc72c9cd7c01a686','bb37113ca43fbc22095f53d02158db51f5690f4cf8f4ce9ae34278d3f521d600','a7829730aaa3a49dbc7d453ddc9e669eb6ff3d38b02b9c86c000fece42207dbe','128134b359c854b905b0e97f2d067e427591a1b6e45347b189d6ab2b67ac4b5f','98de04b3c8480d5f91491db98e36a0c0a09be3f886414692fc499bc829e4700e']::text[]),
('2',67,'2',ARRAY[100,104,107,108,117,118,119,120,121,123,124,125,128,132,133]::bigint[],ARRAY['2:1','2:5','2:8','2:9','2:18','2:19','2:20','2:21','2:22','2:24','2:25','2:26','2:29','2:33','2:34']::text[],ARRAY['8c718637f010c9e50fc8b4aa215c0950712804055eda5b03b2734b2a17cecb89','89fd717b5fa0c4fa5e66858b7dff53ae91624cf43e1167d11b58f8e90b2d18bd','2ba4709cc37459d09c6454d985efca18bd2b1420439ea191955f85f97845cadd','ecdbcd700534ce5c4667be0b8402a8c43be1e3ec6b8829a67eccdb43b4b81050','0f21c49d0859191a5b84c70ab445805428cf9c6b9116da4cab5bb34072102408','6dbd782e9d517cbf17e48d0e9897e8556e045bf8d77f564d1d76a9be2f97420b','0df357d48af950fe7e542518f9889bbb16c7d88c3345f5ea028cd3164bccb366','527023dced70830da94812836f27e7b122ac4091c2f68be1558e9aad0a6fca8d','0a0445f4e5f042eb4165ef398c0235e19c120294a544a5ea28f4ba73e82210b8','7e68ff3fbff2cadcac7a16700cdf287458ac79393aeb0ec704f50bb7bb3c9193','ec54776442afa65727db4947def5a2a549c853b1bbdc196c4ae7b766cf5e2abf','c0b650b468678839c651c21cdd9ae926212251d7f17ecdfd27eb6e63319e1d49','5c88f78a52afa8213a5d4d2fdab70ad0cfeacc110e3c4358ddc4bdb91fc1fe3a','81d80221c6bc6f0c887af406f418c07e87cb454aa31f9851be4b6c38f5342e7a','bd5b21d7ab55af921353b73a9b88c88a77c062fb2c9f2d59e515b5156c5103db']::text[]),
('33.2',278,'33.2',ARRAY[1100,1101,1102,1263,1275,1318,1361,1363,1365,1368,1369,1371,1374,1375,1376]::bigint[],ARRAY['33:34','33:35','33:36','33:197','33:209','33:252','33:295','33:297','33:299','33:302','33:303','33:305','33:308','33:309','33:310']::text[],ARRAY['e413be22079e4948d15761b0d9786b363608b92984fe017692b1080857dfe7ee','9fe5c0e6ab4690a2e81888c739e8e129d659dffdaffce7987ed37c397f3f0cdf','2e284cf1b9156d333bea85afa5d4b88f97fcf35067e7cdce1a9a28e0504cc779','efd37e6c9421ae774cfe46cc384c07c0b7cb1bdb4b88ed1b20a1cbc28890ce7b','5d0dc834b08e5d396a455d4f5aeaa03c7198967f80d92c23830ffb560450667b','87ddfbe187d6871781b831f330bd9df70fe5c3644e8e5f3d72053b1edf0a2e1c','f20da0033a67a2e28c94078b3939225dac973fb78254e5736c8159169ffee439','ce62450c381199d862075378fcc3f510874699da32e89bf0d4c05237409b4185','8867a3e502563fb2d746c3aeff5cd8411c70fbd70195faf39ea16c04d534413a','0c4e7c6f53f4703855cd7ea69ccf324a6a0d92254257f9014f8b85e863d906f2','e5c6c8096279d8b51596f02eb80cc7efd0f9d721af9462827eca4eb5798c6c5a','392a1c6cbea68c213d327b393e66f2aed35ceaa381b7f579239316eda645386a','9c25e91fef4b0f0907bb88c157d94ad0f0ae2e3c29db22e403d10f08fe2285e1','e0fe430db9a73f9e6a2b47fe1b41849a720ee109dcfc65a1b29d8d781dd2aeeb','d25159367ee22d33a9fddfd966e288a7221b486a9f01d17450a196215342feb7']::text[])) AS seed(code,topic_id,assignment_topic_code,question_ids,source_keys,question_sha256)
JOIN topic t ON t.id=seed.topic_id;

COMMIT;
