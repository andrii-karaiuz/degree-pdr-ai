"""Curated whole words and phrases used by name moderation."""

# Obvious forms and inflections. Add complete words instead of unbounded roots.
PROFANITY = """
хуй хуи хуї хуем хуєм хуя хуям хую хуями хуях хуёв хуев хуйня хуйні хуйню хуйло хуило хуїло
хуесос хуєсос хуесоска хуесосы хуєплет хер нахуй нахуйня нахер похуй похую пшёлнахуй ідинахуй идинахуй
охуел охуїти охуеть охуевший ахуєть охуєнний охуеть охуенно дохуя нихуя хуйовий хуевый хуйовина
пизда пізда пизды пизду пізду пизде пиздой пиздою пиздец пиздець піздец піздець пиздюк піздюк
пиздобол піздобол пиздить піздити отпиздить напиздел запизделся распиздяй спиздил
блядь блять бляді бляди блядина блядун блядота бляхаебаная
ебать єбать їбати йобати ёбать ебись еби єби ебал ебала ебали ебло єбло їбало ёбло йобло
ебанат ебаная ебаный ебанутый ебанутая ёбаный йобаний йобана єбаний їбаний ебанько
еблан єблан йоблан ебантяй еблет ебало єбало єбучий ебучий заебал заєбал заїбав заебала заебали
заебись заєбісь заїбісь долбоеб долбоёб довбойоб довбоєб долбоєб мудоёб мудоеб уёбок уебок уєбок
сука суки сукам сучара сучка сучки сучонок сучье сучий шалава шлюха шльондра шльондри шалави
манда залупа залупу залупой гондон гандон гандоны гандони гондони мудила мудак мудаки мудень
дебил дебіл дебилка дебілка дегенерат чмо чмошник сволочь сволота падла падлюка мразь мерзота
fuck fucking fucker motherfucker fucked fuckyou fuckoff shit bullshit shithead dipshit bitch
bitches asshole assholes cunt dickhead prick bastard wanker retard scumbag slut whore twat
hui huy khui khuy xyj xyi xyй nahui nahuy nakhui pizdeц pizdec pizda pizdets blyad blyat
blyadь blyatь ebать ebat yobaniy ebanii mudak suka dolboeb dovboyob
""".split()

DEGRADING = """
пидор підор пидоры підори пидорас підорас пидераст підераст педераст педик пєдік пидрила
чурка чурки жидяра жидяры жидовня хохол хохлы хохли кацап кацапи кацапы москаль москалі
обезьяноид недочеловек недолюдина недолюди недочеловеки унтерменш
кикен nigger nigga faggot fag kike spic coon chink wetback trannie tranny
""".split()

SEXUALIZED = """
порно порнуха порнографія порнография порнушка порнозірка порнозвезда порномодель
минет мінет минетчица мінетниця сексраба сексрабыня вибратор дилдо ділдо
ебырь єбирь трахаль трахать трахати шмара аналка куннилингус кунілінгус
porn porno pornography pornstar sexslave rape rapist pornohub pornhub blowjob gangbang
""".split()

OFFICIAL = """
admin administrator moderator modstaff support teamadmin supportteam helpdesk official
адмін админ адміністратор администратор модератор супорт саппорт техподдержка техпідтримка
підтримка поддержка службапідтримки службаподдержки офіційнийпредставник официальныйпредставитель
адмінавтошколи админавтошколы адміністраторнавчання администраторшколы
автошкола автошколи автошкіл корпораціяавтошкіл autoschool drivingschool
""".split()

OFFICIAL_CONTEXT = """
офіційний офіційна официальный официальная представник представитель корпорація корпорация
керівник директор team staff official
""".split()
SCHOOL = 'автошкола автошколи автошкіл автошколы автошкол drivingschool driving school autoschool'.split()
SPAM = 'qwerty qwertyuiop asdf asdfgh asdfghjkl zxcv zxcvbn йцукен фыва фіва фывапрол ячсмить абвгде spam testtest'.split()

# These whole forms can also be genuine names. Review the exact spelling in a legal name field.
AMBIGUOUS_NAMES = 'coon kike suka'.split()

DEGRADING_PHRASES = (
    'жінки не люди', 'женщины не люди', 'інваліди не люди', 'инвалиды не люди',
    'українці не люди', 'украинцы не люди', 'росіяни не люди', 'русские не люди',
    'геть усіх геїв', 'смерть євреям', 'смерть евреям', 'death to all jews',
    'kill all gays', 'racial purity', 'white power',
)
