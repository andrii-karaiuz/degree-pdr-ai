BEGIN;
-- Orthographic boundaries confirmed against the frozen question PDF.
-- Canonical bank records, source hashes, answer ordinals and assets stay intact.
CREATE TABLE bank_text_correction (
    document_sha256 text NOT NULL CHECK(document_sha256 ~ '^[0-9a-f]{64}$'),
    source_key text NOT NULL,
    ordinal smallint NOT NULL CHECK(ordinal BETWEEN 0 AND 5),
    original text NOT NULL,
    corrected text NOT NULL,
    source_page integer NOT NULL CHECK(source_page > 0),
    CHECK(original <> corrected AND
          regexp_replace(original, '[[:space:]]', '', 'g') = regexp_replace(corrected, '[[:space:]]', '', 'g')),
    PRIMARY KEY(document_sha256,source_key,ordinal,original)
);
INSERT INTO bank_text_correction VALUES
 ('1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf', '1:47', 1, 'Об’єктивна можливістьбачити дорожню обстановку з місця водія.', 'Об’єктивна можливість бачити дорожню обстановку з місця водія.', 9),
 ('1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf', '1:47', 3, 'Максимальна відстань, на якій з місця водія можна чітко розпізнати межіелементів дороги та розміщення учасників руху.', 'Максимальна відстань, на якій з місця водія можна чітко розпізнати межі елементів дороги та розміщення учасників руху.', 9),
 ('1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf', '1:48', 3, 'Погоднимиявищами, такими як дощ, снігопад, туман і тощо', 'Погодними явищами, такими як дощ, снігопад, туман і тощо', 9),
 ('1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf', '33:39', 1, 'Кінець дороги, на якій по спеціально відведеній смузі здійснюється рух транспортних засобів за встановленим маршрутом, мопедів, мотоциклів (за винятком мотоциклів з боковим причепом, мотоколясок, триколіснихтранспортнихзасобів) та велосипедистів.', 'Кінець дороги, на якій по спеціально відведеній смузі здійснюється рух транспортних засобів за встановленим маршрутом, мопедів, мотоциклів (за винятком мотоциклів з боковим причепом, мотоколясок, триколісних транспортних засобів) та велосипедистів.', 276),
 ('1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf', '33:39', 2, 'Кінець дороги, на якій рух транспортних засобів здійснюється за встановленим маршрутом по спеціальновідведенійсмузі, розташованійзправогобокупроїзноїчастини.', 'Кінець дороги, на якій рух транспортних засобів здійснюється за встановленим маршрутом по спеціально відведеній смузі, розташованій з правого боку проїзної частини.', 276),
 ('1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf', '53:1', 1, 'Не більшедев''ятнадцяти.', 'Не більше дев''ятнадцяти.', 507),
 ('1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf', '53:2', 1, 'Після замінигальмівнихколодокзодногобокунеобхідноперевірити тисквресиверах.', 'Після заміни гальмівних колодок з одного боку необхідно перевірити тиск в ресиверах.', 507),
 ('1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf', '53:3', 1, 'Різкезменшенняефективностігальмівногомеханізму.', 'Різке зменшення ефективності гальмівного механізму.', 507),
 ('1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf', '53:3', 2, 'Перегрів гальмівногомеханізму.', 'Перегрів гальмівного механізму.', 507),
 ('1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf', '53:3', 3, 'Втрата керованостіавтомобіля.', 'Втрата керованості автомобіля.', 507),
 ('1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf', '53:4', 1, 'Зменшує величинуходупередньої осі.', 'Зменшує величину ходу передньої осі.', 507),
 ('1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf', '53:4', 2, 'Обмежує кут поворотуколіспередньоїосі.', 'Обмежує кут повороту коліс передньої осі.', 507),
 ('1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf', '53:4', 3, 'Зменшує тиск вгальмівнихкамерахпередньоїосі.', 'Зменшує тиск в гальмівних камерах передньої осі.', 507),
 ('1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf', '53:5', 1, 'Збільшеннядинамікирозгонуавтомобіля.', 'Збільшення динаміки розгону автомобіля.', 507),
 ('1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf', '53:5', 2, 'Збільшення швидкостіскидання зайвого тиску.', 'Збільшення швидкості скидання зайвого тиску.', 507),
 ('1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf', '53:5', 3, 'Прискорення спрацьовування задніх гальмівнихмеханізмів.', 'Прискорення спрацьовування задніх гальмівних механізмів.', 507),
 ('1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf', '53:6', 0, 'Які гальмівнімеханізми задіяніпідчас увімкнення гірського гальма?', 'Які гальмівні механізми задіяні під час увімкнення гірського гальма?', 507),
 ('1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf', '53:6', 4, 'Гальмівнімеханізми не задіяні.', 'Гальмівні механізми не задіяні.', 507);

CREATE FUNCTION bank_display_text(bank_id bigint, key text, option_number integer, body text)
RETURNS text LANGUAGE sql STABLE STRICT AS $$
    SELECT coalesce((
        SELECT c.corrected
        FROM public.source_document d JOIN public.bank_text_correction c ON c.document_sha256=d.sha256
        WHERE d.release_id=bank_id AND d.kind='questions'
          AND c.source_key=key AND c.ordinal=option_number AND c.original=body
    ),body);
$$;

DROP MATERIALIZED VIEW question_search_document;
CREATE MATERIALIZED VIEW question_search_document AS
 SELECT q.id AS question_id,q.release_id,q.source_key,
 split_part(q.source_key,':',2)::integer AS question_number,
 pdr_search_fold(bank_display_text(q.release_id,q.source_key,0,q.body)) AS body_folded,
 coalesce((SELECT string_agg(pdr_search_fold(bank_display_text(q.release_id,q.source_key,o.ordinal,o.body)),chr(30) ORDER BY o.ordinal)
   FROM practice_answer_option o WHERE o.question_id=q.id),'') AS options_folded,
 ARRAY(SELECT pdr_search_fold(bank_display_text(q.release_id,q.source_key,o.ordinal,o.body)) FROM practice_answer_option o WHERE o.question_id=q.id ORDER BY o.ordinal) AS option_texts
 FROM practice_question q;
CREATE UNIQUE INDEX question_search_identity ON question_search_document(question_id);
CREATE INDEX question_search_source ON question_search_document(source_key);
CREATE INDEX question_search_number ON question_search_document(question_number);
CREATE INDEX question_search_body ON question_search_document USING gin(body_folded gin_trgm_ops);
CREATE INDEX question_search_options ON question_search_document USING gin(options_folded gin_trgm_ops);
COMMIT;
