BEGIN;

CREATE TABLE review_semantic_group_revision (
    slug text NOT NULL,
    revision integer NOT NULL CHECK (revision > 0),
    status text NOT NULL CHECK (status IN ('draft', 'reviewed', 'withdrawn')),
    content jsonb NOT NULL CHECK (jsonb_typeof(content) = 'object'),
    reason text NOT NULL,
    actor_id uuid REFERENCES learner_account,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (slug, revision),
    CHECK (actor_id IS NOT NULL OR revision = 1)
);

INSERT INTO review_semantic_group_revision(slug, revision, status, content, reason) VALUES
    ('road-elements', 1, 'reviewed', '{"title":"Елементи дороги","subject":"pdr","relation":"part_and_whole","rationale":"Дорога охоплює різні елементи. Проїзна частина призначена для нерейкових транспортних засобів, трамвайна колія — для рейкових. Умови руху нерейкових транспортних засобів колією визначає розділ 11 ПДР.","members":[{"section":1,"locator":"n1288","sha256":"a2db00cd1866fa9dbb187bbbbbc61ca3c290689b35787345aca3768b0aca3797"},{"section":1,"locator":"n1352","sha256":"f39214c106a0818b86211ed07ba190d2e0b608f2a0101433484daad6d6f7ba25"},{"section":1,"locator":"n1360","sha256":"c9a840f46784d811d0d91c1d428e9bcd23ad21fdccebb9d31f0384c253ebb927"}]}'::jsonb,
     'Під час змістової звірки зіставлено чинні формулювання правил і навчальну мету. Початкові відповідності проєкту.'),
    ('cycling', 1, 'reviewed', '{"title":"Велосипедна інфраструктура","subject":"pdr","relation":"contrast","rationale":"Велосипедна доріжка проходить поза проїзною частиною, а велосипедна смуга розташована в її межах. Для кожної передбачені свої позначення.","members":[{"section":1,"locator":"n1298","sha256":"563356a2f0004a963757cba213f76707956e6e30545265ab84d431fcc5aa656f"},{"section":1,"locator":"n1950","sha256":"b5599cb59161ef578d39680df96a4992b57a842b85e9dfc2d8d922b2b443119f"}]}'::jsonb,
     'Під час змістової звірки зіставлено чинні формулювання правил і навчальну мету. Початкові відповідності проєкту.'),
    ('road-columns', 1, 'reviewed', '{"title":"Колони учасників дорожнього руху","subject":"pdr","relation":"contrast","rationale":"Колону пішоходів утворює організована група людей на проїзній частині. Для колони транспортних засобів важливі також кількість, порядок руху та ближнє світло.","members":[{"section":1,"locator":"n1322","sha256":"775f9ec767889463de3932ddd4aec33666548645717a1d1b1b72154790647ea1"},{"section":1,"locator":"n1323","sha256":"410ac0dcd8bd81e93bf5342476f915841c44c708f4ddc09974b7136c23f92dbe"}]}'::jsonb,
     'Під час змістової звірки зіставлено чинні формулювання правил і навчальну мету. Початкові відповідності проєкту.'),
    ('road-visibility', 1, 'reviewed', '{"title":"Видимість та оглядовість","subject":"pdr","relation":"contrast","rationale":"Оглядовість описує можливість бачити з місця водія. За обмеженої оглядовості огляд дороги звужують її геометрія або об’єкти. Недостатня видимість стосується видимості дороги менш як 300 м у сутінках, тумані та подібних умовах.","members":[{"section":1,"locator":"n1339","sha256":"2df321a829f058b33bc9ee9cb49db280651844710f8aa5e8297ec6fad1f01725"},{"section":1,"locator":"n1338","sha256":"a74c0221f273f1795482e865e34085400a9bc55fe4b74348040802f2cf346fdd"},{"section":1,"locator":"n1336","sha256":"6464ecfdb08e180392ade67626bc1333c102ccbfb5950448a5c5c121e87188dd"}]}'::jsonb,
     'Під час змістової звірки зіставлено чинні формулювання правил і навчальну мету. Початкові відповідності проєкту.'),
    ('pedestrians-sidewalks', 1, 'reviewed', '{"title":"Пішоходи та тротуари","subject":"pdr","relation":"participant_and_space","rationale":"Визначення пішохода пояснює, кого вважають учасником руху пішки. Визначення тротуару пояснює, який елемент дороги призначено для їхнього руху.","members":[{"section":1,"locator":"n1346","sha256":"6202cdc4c360ddc799dbd2a00b1e57fd87589da97dd9f9b2e78a514c1e076974"},{"section":1,"locator":"n1361","sha256":"16370ab1d5e5bc2432909af03b0886c2b9f0c5da90b4dab625b1229f7af96e3c"}]}'::jsonb,
     'Під час змістової звірки зіставлено чинні формулювання правил і навчальну мету. Початкові відповідності проєкту.'),
    ('safe-turn', 1, 'reviewed', '{"title":"Безпека маневру та положення перед поворотом","subject":"pdr","relation":"general_and_specific","rationale":"Пункт 10.1 вимагає перевірити безпеку маневру. Пункт 10.4 додатково визначає положення перед поворотом і винятки.","members":[{"section":10,"locator":"n459","sha256":"83183900d002d8e66fff7c03b1e0c2744845dc8716ea06b5a7e9952855c6e987"},{"section":10,"locator":"n463","sha256":"c6928e8e5659273cbe6a9c4c1d23e50fb744de67c7cc429e3992073c8211e9c6"}]}'::jsonb,
     'Під час змістової звірки зіставлено чинні формулювання правил і навчальну мету. Початкові відповідності проєкту.'),
    ('speed-danger', 1, 'reviewed', '{"title":"Вибір швидкості та реакція на небезпеку","subject":"pdr","relation":"related_situations","rationale":"Пункт 12.1 стосується вибору безпечної швидкості, а 12.3 визначає, як діяти після виявлення небезпеки чи перешкоди.","members":[{"section":12,"locator":"n500","sha256":"92bebb895e45700353eb4b67b487fcb951c15b4ab18043d1e1a3244417cfaba2"},{"section":12,"locator":"n502","sha256":"c23de328d8f574ca2f7c45f5b3d46b5a7086a6578c8e99f9e853b50cc736b2b0"}]}'::jsonb,
     'Під час змістової звірки зіставлено чинні формулювання правил і навчальну мету. Початкові відповідності проєкту.'),
    ('crossing-types', 1, 'reviewed', '{"title":"Регульовані та нерегульовані переходи","subject":"pdr","relation":"contrast","rationale":"Пункт 18.1 описує дії біля нерегульованого переходу. Пункт 18.2 уточнює обов’язок дати дорогу тим, хто закінчує перехід на регульованій ділянці.","members":[{"section":18,"locator":"n634","sha256":"b29497be2df34ece7b456f658eabd056b59c1113bb60a170278b5199dff6e602"},{"section":18,"locator":"n635","sha256":"f6fced43a9e07734bf28ebd1952717e7205524772f96dcfdf84351d2a45a6958"}]}'::jsonb,
     'Під час змістової звірки зіставлено чинні формулювання правил і навчальну мету. Початкові відповідності проєкту.');

COMMIT;
