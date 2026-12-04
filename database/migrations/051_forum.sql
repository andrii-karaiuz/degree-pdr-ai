BEGIN;

CREATE TABLE forum_topic (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind text NOT NULL CHECK (kind IN ('faq','question')),
    author_id uuid REFERENCES learner_account(id) ON DELETE SET NULL,
    updated_by uuid REFERENCES learner_account(id) ON DELETE SET NULL,
    title text NOT NULL CHECK (char_length(title) BETWEEN 5 AND 140),
    question text NOT NULL DEFAULT '',
    question_fingerprint text,
    answer text NOT NULL DEFAULT '',
    sources jsonb NOT NULL DEFAULT '[]',
    video_url text,
    status text NOT NULL,
    rejection_reason text NOT NULL DEFAULT '',
    pinned boolean NOT NULL DEFAULT false,
    sort_order integer NOT NULL DEFAULT 100 CHECK (sort_order >= 0),
    revision integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((kind='faq' AND status IN ('draft','published') AND author_id IS NULL AND question='')
        OR (kind='question' AND status IN ('new','waiting','answered','published','hidden','rejected') AND question<>'')),
    CHECK (status<>'published' OR answer<>''),
    CHECK (status<>'rejected' OR rejection_reason<>'')
);

CREATE INDEX forum_topic_public_order ON forum_topic (kind,pinned DESC,sort_order,created_at DESC,id)
WHERE status='published';
CREATE INDEX forum_topic_author ON forum_topic (author_id,created_at DESC);
CREATE INDEX forum_topic_queue ON forum_topic (kind,status,created_at DESC);

INSERT INTO forum_topic (id,kind,title,answer,sources,video_url,status,pinned,sort_order)
VALUES
('67351000-57a1-4aa0-9000-000000000001','faq','Як записатися на іспит у сервісному центрі МВС?',
$answer$1. Відкрийте офіційний сервіс «Е-запис». Якщо сторінка не відкривається, перейдіть до інструкції ГСЦ МВС і скористайтеся кнопкою «Е-запис» внизу.
2. Пройдіть електронну ідентифікацію через ID.GOV.UA доступним вам способом. Зазначте номер телефону та електронну адресу.
3. Оберіть послугу складання теоретичного або практичного іспиту.
4. Виберіть зручний сервісний центр МВС.
5. Виберіть доступну дату та час.
6. Підтвердьте запис і збережіть номер талона.
7. Прибудьте завчасно й візьміть документи для обраного іспиту.

Записатися також можна через офіційний мобільний застосунок «Е-запис» або через термінал сервісного центру на день звернення, якщо є вільні місця.$answer$,
'[{"label":"Перейти до Е-запису","url":"https://eqn.hsc.gov.ua/"},{"label":"Інструкція ГСЦ МВС з Е-запису","url":"https://hsc.gov.ua/e-zapis/"}]',
'https://youtu.be/QpQ1YlfSIZ4?si=GBShtLRy5dGF9hGR','published',true,10),
('67351000-57a1-4aa0-9000-000000000002','faq','Що робити в день теоретичного іспиту?',
$answer$1. Прибудьте до сервісного центру МВС приблизно за 15 хвилин до часу запису.
2. Перевірте номер талона. Якщо онлайн-запису немає, уточніть, чи доступний талон у терміналі на сьогодні. Вільні місця можуть закінчитися.
3. Стежте за номером талона на моніторі та дочекайтеся виклику до адміністратора.
4. Підготуйте документи: паспорт або ID-картку, РНОКПП, відомості про місце проживання чи витяг за потреби, чинну медичну довідку для відповідної категорії. Якщо відкриваєте додаткову категорію, візьміть наявне посвідчення водія.
5. Пред’явіть документи адміністратору для перевірки та оформлення іспиту.
6. Уточніть порядок оплати в сервісному центрі й збережіть підтвердження.
7. Після оформлення дочекайтеся виклику на іспит.
8. Після невдалої спроби має минути 10 календарних днів. Наступна спроба можлива на 11-й день. Відлік починається з дня, що йде за днем невдалої спроби.

Перед візитом звірте перелік документів, порядок оплати й організаційні деталі на сайті ГСЦ МВС.$answer$,
'[{"label":"Документи для складання іспитів","url":"https://hsc.gov.ua/2026/07/29/yaki-dokumenti-potribni-dlya-skladannya-ispitiv-u-servisnomu-tsentri-mvs/"},{"label":"Строк між спробами складання іспиту","url":"https://hsc.gov.ua/2026/07/10/povtorne-skladannya-ispitu-chomu-mizh-sprobami-maye-projti-10-kalendarnih-dniv/"}]',
NULL,'published',true,20),
('67351000-57a1-4aa0-9000-000000000003','faq','Що робити в день практичного іспиту?',
$answer$1. Прибудьте до сервісного центру МВС за 15–20 хвилин до часу в талоні.
2. Стежте за номером талона на моніторі й дочекайтеся виклику до столу реєстрації. Передбачте час на можливі затримки.
3. Підготуйте паспорт або ID-картку, РНОКПП, відомості про місце проживання чи витяг за потреби та чинну медичну довідку. Тримайте під рукою талон і підтвердження оплати, якщо вже сплатили. Для відкриття додаткової категорії візьміть наявне посвідчення водія.
4. Після перевірки документів зареєструйтеся на іспит.
5. Уточніть, де чекати на автомобіль відповідної категорії. Залежно від запису та чинного порядку іспит можна складати на авто сервісного центру або навчального закладу.
6. Дочекайтеся запрошення на практичний іспит.

За інформацією ГСЦ МВС у 2026 році, практичний іспит коштує 420 грн. Можлива додаткова банківська комісія. Перед оплатою перевірте актуальну вартість.$answer$,
'[{"label":"Запитання та відповіді про практичний іспит","url":"https://hsc.gov.ua/index/poslugi/faq/shho-varto-znati-pro-praktichnij-ispit-v-servisnomu-tsentri-mvs/"},{"label":"Регіональний сервісний центр МВС","url":"https://kha.hsc.gov.ua/"}]',
NULL,'published',true,30);

COMMIT;
