"""National priorities use the RP clock and the existing diplomacy inbox."""
import time
from functools import lru_cache

import agreements as ag
import campaign as cp
import database as db
import mapnews
import miniapp_api as api
import simulation
import world

# title, duration in game days, reward, size, all required predecessors
COMMON = {
    "civil": ("Развитие промышленности", 35, "build", 8, ()),
    "infrastructure": ("Механизация стройки", 56, "build", 7, ("civil",)),
    "arsenals": ("Военные заказы", 49, "arms", 10, ("civil",)),
    "shipyards": ("Расширение верфей", 49, "navy", 12, ("civil",)),
    "motor": ("Серийные грузовики", 42, "truck", 12, ("infrastructure", "arsenals")),
    "airframes": ("Сборка самолётов", 49, "aircraft", 10, ("arsenals",)),
    "harbours": ("Поточная сборка судов", 56, "navy", 8, ("shipyards",)),
    "council": ("Общественный диалог", 35, "stability", 5, ()),
    "cohesion": ("Национальное единство", 49, "stability", 7, ("council",)),
    "guilds": ("Технические училища", 42, "build", 4, ("council",)),
    "charter": ("Трудовая хартия", 56, "arms", 5, ("cohesion","guilds")),
}
LABEL = {"build": "Скорость строительства", "arms": "Военное производство",
         "navy": "Выпуск кораблей", "stability": "Стабильность",
         "weapon": "Выпуск пехотного оружия", "aircraft": "Выпуск самолётов",
         "tank": "Выпуск танков", "truck": "Выпуск грузовиков", "armored": "Выпуск бронемашин"}

# Each national programme splits into two specialisations, then joins at a final focus.
# Keep the keys from v11 so that finished and running programmes survive the upgrade.
def branch(root, left, right, left_next, right_next, final):
    nodes = (root, left, right, left_next, right_next, final)
    parents = ((), (0,), (0,), (1,), (2,), (3, 4))
    return {key: (title, days, effect, n, tuple(nodes[i][0] for i in pre))
            for (key, title, days, effect, n), pre in zip(nodes, parents, strict=True)}


def programme(iso, *items):
    # IDs are persistent save keys. Use the same positions only for this initial set.
    return branch(*[(iso.lower() + "_" + suffix, title, days, effect, n)
                    for (title, effect, n), suffix, days in zip(
                        items, ("start", "west", "east", "west2", "east2", "finish"),
                        (35, 42, 42, 49, 49, 63), strict=True)])


NATIONAL = {
    "DEU": branch(
        ("roads", "Сеть автобанов", 56, "build", 10),
        ("ruhr", "Сталь Рура", 42, "arms", 5),
        ("bremen", "Верфи Бремена", 42, "navy", 8),
        ("panzer", "Танковые цеха Касселя", 49, "tank", 12),
        ("kiel", "Кильский арсенал", 49, "navy", 9),
        ("standards", "Единый стандарт деталей", 63, "truck", 12)),
    "CHN": branch(
        ("interior", "Заводы внутренних провинций", 56, "arms", 10),
        ("yangtze", "Переправы через Янцзы", 42, "build", 6),
        ("hanyang", "Арсенал Ханьяна", 42, "weapon", 10),
        ("yunnan", "Юньнаньский тракт", 49, "truck", 12),
        ("chengdu", "Авиамастерские Чэнду", 49, "aircraft", 12),
        ("provincial", "Совет провинций", 63, "stability", 7)),
    "RUS": branch(
        ("plan", "Пятилетний план", 70, "build", 12),
        ("ural", "Уральские арсеналы", 56, "arms", 10),
        ("volga", "Энергия Волги", 42, "build", 5),
        ("tankograd", "Танкоград", 49, "tank", 12),
        ("gorky", "Автозавод в Горьком", 49, "truck", 12),
        ("siberia", "Сибирские авиазаводы", 63, "aircraft", 12)),
    "USA": branch(
        ("public_works", "Федеральные общественные работы", 56, "build", 10),
        ("detroit", "Конвейеры Детройта", 42, "truck", 10),
        ("oceans", "Флот двух океанов", 70, "navy", 15),
        ("arsenal", "Детройтский танковый арсенал", 49, "tank", 12),
        ("seattle", "Авиазаводы Сиэтла", 49, "aircraft", 12),
        ("democracy", "Арсенал демократии", 63, "arms", 7)),
    "GBR": branch(
        ("admiralty", "Программа Адмиралтейства", 56, "navy", 15),
        ("clyde", "Верфи Клайда", 42, "navy", 7),
        ("midlands", "Заводы Мидлендса", 42, "arms", 5),
        ("convoys", "Атлантические конвои", 49, "stability", 5),
        ("spitfire", "Истребители Саутгемптона", 49, "aircraft", 13),
        ("ministry", "Министерство снабжения", 63, "build", 7)),
    "JPN": branch(
        ("pacific", "Тихоокеанские верфи", 56, "navy", 15),
        ("kure", "Арсенал Куре", 42, "navy", 7),
        ("nagoya", "Авиазаводы Нагои", 42, "aircraft", 10),
        ("osaka", "Оружейники Осаки", 49, "weapon", 10),
        ("yokohama", "Моторы Иокогамы", 49, "truck", 10),
        ("islands", "Промышленность островов", 63, "build", 8)),
    "FRA": branch(
        ("accord", "Национальное соглашение", 49, "stability", 8),
        ("maginot", "Инженеры линии Мажино", 42, "build", 7),
        ("toulon", "Тулонский арсенал", 42, "navy", 10),
        ("renault", "Танки Бийанкура", 49, "tank", 12),
        ("toulouse", "Авиазаводы Тулузы", 49, "aircraft", 12),
        ("armament", "Единый заказ на вооружение", 63, "arms", 7)),
    "ITA": branch(
        ("industry", "Промышленность Севера", 56, "arms", 10),
        ("turin", "Моторы Турина", 42, "truck", 10),
        ("genoa", "Генуэзские верфи", 42, "navy", 10),
        ("milan", "Авиазаводы Милана", 49, "aircraft", 12),
        ("taranto", "Арсенал Таранто", 49, "navy", 8),
        ("south", "Развитие Юга", 63, "build", 7)),
    "POL": programme("POL", ("Четырёхлетний план","build",7), ("Верфи Гдыни","navy",12),
        ("Центральный промрайон","arms",6), ("Балтийская магистраль","build",5),
        ("Авиация Мельца","aircraft",12), ("Оружейники Радома","weapon",14)),
    "ROU": programme("ROU", ("Нефть Плоешти","build",7), ("Промыслы Праховы","truck",10),
        ("Заводы Брашова","aircraft",10), ("Порт Констанцы","navy",12),
        ("Сталь Решицы","arms",5), ("Карпатские мастерские","weapon",14)),
    "BGR": programme("BGR", ("Земельные кооперативы","stability",6), ("Варненские доки","navy",10),
        ("Арсенал Казанлыка","weapon",10), ("Дороги Балкан","build",6),
        ("Самолёты Ловеча","aircraft",12), ("Софийский промпояс","arms",7)),
    "HUN": programme("HUN", ("Дьёрская программа","build",7), ("Дунайские заводы","arms",5),
        ("Моторы Чепеля","truck",10), ("Танки Будапешта","tank",12),
        ("Бронемашины Раба","armored",12), ("Объединение мастерских Пешта","stability",7)),
    "CZE": programme("CZE", ("Промышленный совет Праги","build",7), ("Заводы Пльзеня","tank",10),
        ("Оружейники Брно","weapon",10), ("Пражские грузовики","truck",12),
        ("Авиазавод Летняны","aircraft",12), ("Моравский промпояс","arms",7)),
    "AUT": programme("AUT", ("Венский компромисс","stability",6), ("Оружие Штайра","weapon",10),
        ("Альпийские тоннели","build",7), ("Автомобили Граца","truck",12),
        ("Металлургия Линца","arms",5), ("Венские моторы","aircraft",12)),
    "FIN": programme("FIN", ("Карельские дороги","build",7), ("Мастерские Тампере","aircraft",10),
        ("Гражданская оборона общин","stability",5), ("Доки Турку","navy",12),
        ("Винтовки Ювяскюля","weapon",12), ("Северные арсеналы","arms",7)),
    "SWE": programme("SWE", ("Руда Кируны","build",7), ("Сталь Бофорса","arms",5),
        ("Верфи Гётеборга","navy",12), ("Танки Ландскруны","tank",12),
        ("Авиация Линчёпинга","aircraft",12), ("Шведская стандартизация","truck",14)),
    "NOR": programme("NOR", ("Энергия фьордов","build",7), ("Бергенские верфи","navy",12),
        ("Арсенал Конгсберга","weapon",10), ("Торговый флот Осло","navy",8),
        ("Северные дороги","truck",12), ("Совет прибрежных общин","stability",7)),
    "DNK": programme("DNK", ("Соглашение кооперативов","stability",6), ("Доки Копенгагена","navy",12),
        ("Дороги Ютландии","build",6), ("Дизели Зеландии","truck",12),
        ("Оружейные цеха Мадсена","weapon",12), ("Датский промышленный союз","arms",7)),
    "TUR": programme("TUR", ("Анатолийские железные дороги","build",7), ("Сталелитейный Карабюк","arms",5),
        ("Верфи Гёльджюка","navy",12), ("Самолёты Кайсери","aircraft",12),
        ("Торговля через проливы","stability",5), ("Арсеналы Кырыккале","weapon",14)),
    "GRC": programme("GRC", ("Модернизация Пирея","navy",10), ("Дороги Пинда","build",6),
        ("Эгейские конвои","navy",8), ("Афинские арсеналы","weapon",12),
        ("Авиация Фалера","aircraft",12), ("Совет Эллады","stability",7)),
    "SRB": programme("SRB", ("Белградский промышленный совет","build",7), ("Арсенал Крагуеваца","weapon",10),
        ("Авиазаводы Земуна","aircraft",10), ("Грузовики Прибоя","truck",12),
        ("Мосты через Саву","build",5), ("Дунайские предприятия","arms",7)),
    "ESP": programme("ESP", ("Кортесы в Мадриде","stability",6), ("Верфи Ферроля","navy",12),
        ("Промышленность Бильбао","arms",5), ("Средиземноморские порты","build",6),
        ("Авиация Хетафе","aircraft",12), ("Арсенал Толедо","weapon",14)),
    "PRT": programme("PRT", ("План Лиссабона","build",7), ("Верфи Тежу","navy",12),
        ("Арсенал Браку-ди-Прата","weapon",10), ("Азоры и Мадейра","stability",5),
        ("Мастерские Алверки","aircraft",12), ("Атлантическая программа","navy",10)),
    "NLD": programme("NLD", ("Осушение Зёйдерзе","build",7), ("Верфи Роттердама","navy",12),
        ("Авиация Фоккера","aircraft",10), ("Североморская торговля","stability",5),
        ("Грузовики Эйндховена","truck",12), ("Судостроение Рейна","navy",10)),
    "BEL": programme("BEL", ("Промышленная Валлония","build",7), ("Оружие Эрсталя","weapon",12),
        ("Порт Антверпена","navy",10), ("Сталь Льежа","arms",5),
        ("Дороги Фландрии","truck",12), ("Брюссельское соглашение","stability",7)),
    "CAN": programme("CAN", ("Освоение прерий","build",7), ("Верфи Галифакса","navy",12),
        ("Заводы Онтарио","truck",10), ("Авиация Монреаля","aircraft",12),
        ("Броня Виндзора","tank",12), ("Программа снабжения доминиона","arms",7)),
    "AUS": programme("AUS", ("Союз штатов","stability",6), ("Доки Сиднея","navy",12),
        ("Сталь Ньюкасла","arms",5), ("Самолёты Мельбурна","aircraft",12),
        ("Дороги глубинки","build",6), ("Австралийские моторы","truck",14)),
    "BRA": programme("BRA", ("Индустриализация Бразилии","build",7), ("Сталь Волта-Редонды","arms",5),
        ("Доки Рио","navy",12), ("Моторы Сан-Паулу","truck",12),
        ("Авиация Лагоа-Санта","aircraft",12), ("Промышленный пакт штатов","stability",7)),
    "ARG": programme("ARG", ("Дороги Пампы","build",7), ("Самолёты Кордовы","aircraft",10),
        ("Верфи Ла-Платы","navy",12), ("Моторы Буэнос-Айреса","truck",12),
        ("Арсеналы Росарио","weapon",12), ("Аргентинская металлургия","arms",7)),
    "MEX": programme("MEX", ("Мексиканская нефтяная программа","build",7), ("Сталь Монтеррея","arms",5),
        ("Доки Веракруса","navy",12), ("Оружейники столицы","weapon",12),
        ("Магистрали Мексики","truck",12), ("Союз штатов и общин","stability",7)),
    "ETH": programme("ETH", ("Совет провинций Эфиопии","stability",6), ("Дороги Шоа","build",6),
        ("Гвардейские мастерские","weapon",10), ("Автоколонны Аддис-Абебы","truck",12),
        ("Авиация Бишофту","aircraft",12), ("Промышленность нагорья","arms",7)),
    "IND": programme("IND", ("Индийский промышленный совет","build",7), ("Сталь Джамшедпура","arms",5),
        ("Доки Бомбея","navy",12), ("Оружейники Ишапура","weapon",12),
        ("Авиация Бангалора","aircraft",12), ("Всеиндийская сеть дорог","truck",14)),
}
# Diplomatic starts remain optional so occupied Austria or Taiwan cannot block industry.
NATIONAL["DEU"].update({
    "anschluss": ("Аншлюс Австрии", 70, "union", 0, ()),
    "danube": ("Дунайская дипломатия", 49, "stability", 5, ("anschluss",)),
})
NATIONAL["CHN"].update({
    "one_china": ("Политика единого Китая", 70, "union", 0, ()),
    "dialogue": ("Переговоры с провинциями", 49, "stability", 5, ("one_china",)),
})
TERMS = {"DEU": "Предложить Австрии войти в состав Германии",
         "CHN": "Предложить передачу областей Тайваня Китаю"}


# Each pair of paths is mutually exclusive. Rewards are granted only at completion.
ROUTES = {
    "RUS": ("Сохранить власть Советов", "communism", "Союзные комбинаты",
            "Созвать Земский собор", "monarchism", "Земское самоуправление"),
    "CHN": ("Республика пяти властей", "democracy", "Нанкинские реформы",
            "Власть народных советов", "communism", "Сельские кооперативы"),
    "USA": ("Сохранить федерацию", "democracy", "Заказы Конгресса",
            "Съезд профсоюзов", "communism", "Рабочие советы штатов"),
    "GBR": ("Власть парламента", "democracy", "Заказы Вестминстера",
            "Власть короны", "monarchism", "Совет королевства"),
    "FRA": ("Защитить республику", "democracy", "Реформа Национального собрания",
            "Реставрация Бурбонов", "monarchism", "Версальский совет"),
    "ITA": ("Власть Великого совета", "fascism", "Государственные корпорации",
            "Вернуть власть королю", "monarchism", "Савойский кабинет"),
    "JPN": ("Власть императорского двора", "monarchism", "Императорские заказы",
            "Кабинет парламента", "democracy", "Гражданское правительство"),
    "POL": ("Продолжить санацию", "nationalism", "Государственная оборона",
            "Вернуть власть сейму", "democracy", "Союз воеводств"),
    "ROU": ("Королевское правительство", "monarchism", "Королевские заводы",
            "Парламентская республика", "democracy", "Реформы Бухареста"),
    "BGR": ("Укрепить царскую власть", "monarchism", "Царские арсеналы",
            "Народная республика", "communism", "Болгарские земледельцы"),
    "HUN": ("Сохранить регентство", "nationalism", "Заказы регента",
            "Вернуть Габсбургов", "monarchism", "Королевский сейм"),
    "ESP": ("Республиканские кортесы", "democracy", "Республиканские арсеналы",
            "Испанская реставрация", "monarchism", "Соглашение с провинциями"),
    "AUT": ("Федеративная республика", "democracy", "Экономика земель",
            "Вернуть императорский дом", "monarchism", "Венский двор"),
    "TUR": ("Светская республика", "democracy", "Государственные фабрики",
            "Возвратить султанат", "monarchism", "Совет султана"),
    "SRB": ("Королевская уния", "monarchism", "Королевские мастерские",
            "Федерация народов", "communism", "Совет республик"),
    "GRC": ("Власть короны", "monarchism", "Королевские заказы",
            "Эллинская республика", "democracy", "Афинское собрание"),
    "BRA": ("Президентская республика", "democracy", "Федеральные заказы",
            "Возродить империю", "monarchism", "Совет императора"),
    "CZE": ("Пражская демократия", "democracy", "Заказы Национального собрания",
            "Совет рабочих Богемии", "communism", "Словацкие кооперативы"),
    "FIN": ("Власть эдускунты", "democracy", "Заказы парламента Финляндии",
            "Финская корона", "monarchism", "Совет великого княжества"),
    "SWE": ("Народный дом", "democracy", "Программа риксдага",
            "Правление Бернадотов", "monarchism", "Королевские стройки"),
    "NOR": ("Сохранить стортинг", "democracy", "Оборонная комиссия Осло",
            "Кабинет короля", "monarchism", "Королевские дороги"),
    "DNK": ("Правление фолькетинга", "democracy", "Датские казённые заказы",
            "Прямая власть короля", "monarchism", "Дворцовая канцелярия"),
    "BEL": ("Бельгийская федерация", "democracy", "Брюссельские контракты",
            "Королевский кабинет", "monarchism", "Комиссия короны"),
    "NLD": ("Генеральные штаты", "democracy", "Голландские оборонные заказы",
            "Оранская монархия", "monarchism", "Королевские дамбы"),
    "PRT": ("Новое государство", "nationalism", "Корпоративные заказы",
            "Лиссабонская республика", "democracy", "Городские собрания"),
    "ETH": ("Трон Соломонидов", "monarchism", "Императорские арсеналы",
            "Федерация общин", "democracy", "Советы нагорья"),
    "CAN": ("Верность короне", "monarchism", "Канадские заказы короны",
            "Канадская республика", "democracy", "Конференция провинций"),
    "AUS": ("Сохранить доминион", "monarchism", "Контракты Содружества",
            "Республика Австралия", "democracy", "Совет штатов Канберры"),
    "MEX": ("Президентская федерация", "democracy", "Контракты Конгресса",
            "Власть аграрных советов", "communism", "Союз мексиканских общин"),
    "ARG": ("Национальный конгресс", "democracy", "Государственные заказы Буэнос-Айреса",
            "Военная директория", "nationalism", "Инженерный корпус Пампы"),
    "IND": ("Парламентская федерация", "democracy", "Союз промышленников",
            "Союз княжеств", "monarchism", "Палата князей"),
}
DEFAULT_ROUTES = ("Парламентская республика", "democracy", "Заказы парламента",
                  "Народные советы", "communism", "Сеть кооперативов")
LABEL["regime"] = "Государственный строй"


def politics(a):
    if a == "DEU":
        import society
        head = str(society.profile_fields(a).get("president", "")).casefold()
        historical = 1933 <= int(db.get_setting("rp_start_year") or 1936) < 1945
        hitler = ("гитлер" in head or "hitler" in head) if head else historical
        return {
            "reich": ("Сохранить режим" if hitler else "Однопартийный режим", 42, "regime", "fascism", ()),
            "opposition": ("Свергнуть Гитлера" if hitler else "Временное правительство", 42, "regime", "nationalism", ()),
            "central": ("Централизация заказов", 56, "arms", 8, ("reich",)),
            "kaiser": ("Вернуть кайзера", 56, "regime", "monarchism", ("opposition",)),
            "republic": ("Восстановить республику", 56, "regime", "democracy", ("opposition",)),
            "imperial_fleet": ("Императорский флот", 49, "navy", 12, ("kaiser",)),
            "bundesrat": ("Совет земель", 49, "build", 8, ("republic",)),
        }
    first, left, one, second, right, two = ROUTES.get(a, DEFAULT_ROUTES)
    return {
        "course_a": (first, 42, "regime", left, ()),
        "course_b": (second, 42, "regime", right, ()),
        "course_a2": (one, 49, "arms", 6, ("course_a",)),
        "course_b2": (two, 49, "build", 7, ("course_b",)),
    }


def apply_regime(d, a, key, ideology):
    import society
    profile = d.setdefault("identities", {}).setdefault(a, {})
    profile["ideology"] = ideology
    profile["version"] = profile.get("version", 0) + 1
    society.set_profile_field(a, "ideology", cp.IDEOLOGIES[ideology])
    title = cp.IDEOLOGIES[ideology]
    if a == "DEU" and key in ("opposition", "kaiser", "republic"):
        leader = {"opposition":"Временное правительство", "kaiser":"Германский кайзер",
                  "republic":"Федеральный президент"}[key]
        profile["head"] = leader
        society.set_profile_field(a, "president", leader)
        for field in ("pm", "vice_president"):
            value = str(society.profile_fields(a).get(field, "")).lower()
            if "гитлер" in value or "hitler" in value:
                society.set_profile_field(a, field, "")
        title += " · " + leader
        # Preserve a name explicitly chosen by the player.
        if not profile.get("name"):
            profile["name"] = {"opposition":"Германия", "kaiser":"Германская империя",
                               "republic":"Германская республика"}[key]
            profile["courseName"] = True
        elif profile.get("courseName"):
            profile["name"] = "Германская империя" if key == "kaiser" else "Германская республика"
    return title


def proposal(d, a):
    owners = ag.owners()
    control = (simulation.clock() or {}).get("control", {})
    if a == "DEU":
        b = "AUT"
        areas = {p: k for p, k in owners.items() if k == b}
        if not areas or not any(p.startswith("AUT-") for p in areas):
            raise ValueError("Нет самостоятельной Австрии на карте")
    elif a == "CHN":
        areas = {p: k for p, k in owners.items() if p.startswith("TWN-") and k != a}
        if not areas or len(set(areas.values())) != 1:
            raise ValueError("Нужен один внешний владелец областей Тайваня")
        b = next(iter(areas.values()))
    else:
        raise ValueError("Нет такого предложения")
    subjects = world._load("vassals", {})
    if a in subjects or subjects.get(b, a) != a or b in subjects.values():
        raise ValueError("Сначала урегулируйте зависимость стран")
    if any(world.at_war(k) or k in cp.frozen_states(d) for k in (a, b)):
        raise ValueError("Обе страны должны быть в мире")
    if a not in cp.available_states(d) or any(control.get(p, b) != b for p in areas):
        raise ValueError("Есть оккупированные области")
    full = all(p in areas for p, k in owners.items() if k == b)
    if full and (world.annexed_by(b) or (a == "CHN" and b != "TWN")):
        raise ValueError("Сначала урегулируйте границы зависимых территорий")
    return dict(a=a, b=b, areas=areas, full=full)


def check_union(x):
    current = proposal(cp.read(), x["a"])
    if any(x.get(k) != val for k, val in current.items()):
        raise ValueError("Границы изменились, прежнее предложение недействительно")


def ratify(x):
    import aiwars
    if x["full"]:
        cp.write("annexed", {**world.direct_annexations(), x["b"]: x["a"]})
        aiwars.release_vassal(x["b"])
    else:
        api._handover(dict.fromkeys(x["areas"], x["a"]))
    cp.invalidate()


def offer(d, x):
    a, b = x["a"], x["b"]
    check_union(x)
    data = ag.read()
    data["seq"] += 1
    key = str(data["seq"])
    what = "вся страна" if x["full"] else "только области Тайваня"
    terms = f"{cp.name(b)} → {cp.name(a)} · {what} ({len(x['areas'])} обл.)"
    item = dict(x, id=key, kind="union", terms=terms, status="pending", ts=time.time(),
                annex=True, puppet=False, dmz=False)
    data["items"][key] = item
    if b in api.players_map():
        ag.event(item)
        cp.notify(b, terms + f". Ответьте /otvet да {key} или /otvet нет {key}")
        result = "Предложение отправлено. Требуется ответ второй стороны."
    else:
        r = cp.relations(d)
        protected = any(i != a and j == b for i, j in r["guarantee"])
        partners = set(r["allies"].get(b, [])) - {a}
        consent = r["subjects"].get(b) == a or (
            not protected and not partners and db.get_state(a)["stability"] >= 60
            and (b == "AUT" or b == "TWN" and a in r["allies"].get(b, [])))
        ag.decide(data, item, consent)
        result = ag.decision_text(item)
    cp.write(ag.KEY, data)
    return result


COUPS = {"opposition", "course_b"}


def coup_reason(d, a):
    if world.at_war(a) or a in cp.frozen_states(d):
        return "Сначала завершите войну и мирную конференцию"
    protected = {pid for x in d.get("autonomy", {}).values() for pid in x["areas"]}
    dmz = ag.read()["dmz"]
    control = (simulation.clock() or {}).get("control", {})
    home = [pid for pid,k in ag.owners().items() if k == a and control.get(pid,a) == a
            and not dmz.get(pid) and pid not in protected]
    if len(home) < 2:
        return "Нужны хотя бы две свои области под контролем вне ДМЗ"
    units = api._army_all().get(a, {}).get("units")
    if units is not None and len(units) < 2:
        return "Нужны хотя бы две дивизии для разделения армии"
    return ""


def view(d, a):
    if not a:
        return []
    try:
        today = cp.now_rp().toordinal()
    except ValueError:
        return []
    state = d.get("focuses", {}).get(a, {})
    active = state.get("active", {})
    national = NATIONAL.get(a, {})
    policy = politics(a)
    for saved_key,saved_title in state.get("titles", {}).items():
        if saved_key in policy:
            policy[saved_key] = (saved_title, *policy[saved_key][1:])
    catalog = national | COMMON | policy
    other = {x:y for l,r in (("reich","opposition"), ("kaiser","republic"), ("course_a","course_b"))
             for x,y in ((l,r),(r,l))}
    excluded = {}
    out = []
    for key, (title, days, effect, n, pre) in catalog.items():
        locked = ""
        done = key in state.get("done", [])
        running = key == active.get("id")
        missing = [catalog[parent][0] for parent in pre if parent not in state.get("done", [])]
        if missing and not (running or done):
            locked = "Сначала — " + " и ".join(missing)
        rival = other.get(key)
        if state.get("failed") == key:
            excluded[key] = rival
        if rival and (rival in state.get("done", []) or rival == active.get("id")):
            excluded[key] = rival
        for parent in pre:
            if parent in excluded:
                excluded[key] = excluded[parent]
        if key in excluded:
            locked = ("Переворот подавлен" if state.get("failed") and excluded[key]==other.get(state["failed"])
                      else "Выбран другой путь — " + catalog[excluded[key]][0])
        civil = key in COUPS
        if key in policy and not done and not running and not locked:
            if a in d.get("civilWars", {}):
                locked = "Сначала завершите гражданскую войну"
            elif civil:
                locked = coup_reason(d, a)
        if effect == "regime":
            desc = "Новый строй — " + cp.IDEOLOGIES[n] + "."
            if civil:
                desc += " Начнётся гражданская война. Прежняя власть получит около 40% областей и дивизий. Вы сохраните столицу."
            if key == "opposition":
                desc += " После победы — выбор между кайзером и республикой."
            if key == "kaiser":
                desc += " К власти вернётся кайзер."
        elif effect == "union":
            desc = TERMS[a] + ". Нужны мир и согласие второй стороны."
            if a == "CHN":
                desc += " Принятие курса даёт +4 п. п. стабильности независимо от ответа."
            if not done and not running:
                try:
                    proposal(d, a)
                except ValueError as exc:
                    locked = str(exc)
        else:
            desc = f"{LABEL[effect]} +{n}" + (" п. п." if effect == "stability" else "%")
        tree = "national" if key in national else "society" if key in ("council","cohesion","guilds","charter") else "industry"
        if key in policy:
            tree = "politics"
        out.append(dict(id=key, title=title, days=days, national=key in national,
                        rival=catalog[rival][0] if rival else "", excluded=key in excluded,
                        tree=tree, requires=list(pre), effect=effect, civil=civil,
                        deploying=running and a in d.get("civilOrders", {}),
                        done=done, running=running, locked=locked, desc=desc,
                        left=max(0, active["end"] - today) if running else days))
    return out


def start(d, a, p):
    day = cp.now_rp().toordinal()
    key = p.get("kind")
    state = d.setdefault("focuses", {}).setdefault(a, {})
    if a in d.get("civilOrders", {}):
        raise ValueError("Раздел армии уже начался")
    if p["op"] == "cancelFocus":
        if not key or state.get("active", {}).get("id") != key:
            raise ValueError("Фокус уже изменился")
        del state["active"]
        cp.write(cp.KEY, d)
        return "Фокус отменён"
    if state.get("active") or a not in cp.available_states(d):
        raise ValueError("Нельзя начать фокус сейчас")
    row = next((f for f in view(d, a) if f["id"] == key), None)
    if not row or row["done"] or row["locked"]:
        raise ValueError((row or {}).get("locked") or "Фокус недоступен")
    active = dict(id=key, end=day + row["days"], title=row["title"])
    if key in ("anschluss", "one_china"):
        active["proposal"] = proposal(d, a)
    state["active"] = active
    cp.write(cp.KEY, d)
    return "Начат фокус «" + row["title"] + "»"


def choose_bot(d, a, state, day, at_war, stability, coastal):
    """Use only civilian/industrial programmes and compatible domestic policy.
    A bot does not change borders or start a coup to collect a bonus.
    """
    import society
    done = set(state.get("done", []))
    national = NATIONAL.get(a, {})
    choices = national | COMMON
    if a != "DEU" and "course_b" not in done:
        policy = politics(a)
        existing = d.get("identities", {}).get(a, {}).get("ideology")
        if not existing:
            label = society.profile_fields(a).get("ideology", "")
            existing = next((k for k,v in cp.IDEOLOGIES.items() if v == label), None)
        if existing == policy["course_a"][3]:
            choices.update({k:policy[k] for k in ("course_a", "course_a2")})
    best = None
    for key, (title, days, effect, size, pre) in choices.items():
        if key in done or not done.issuperset(pre) or effect == "union":
            continue
        if effect == "navy" and not coastal:
            continue
        score = 15 if key in national else 0
        if stability < 50 and effect == "stability":
            score += 100
        if at_war:
            score += {"arms":75,"weapon":80,"tank":60,"aircraft":55,"truck":48,"armored":50,
                      "build":35,"navy":20}.get(effect, 0)
        else:
            score += {"build":50,"stability":28,"arms":30,"navy":25,"regime":22}.get(effect, 15)
        # Stable tie-breaker, independent of Python's process-specific hash seed.
        score += sum((i+1)*ord(ch) for i,ch in enumerate(key+a)) % 13
        candidate = (score, key, title, days)
        if best is None or candidate > best:
            best = candidate
    if best:
        _, key, title, days = best
        state["active"] = dict(id=key, title=title, end=day+days, bot=True)


def complete(d, a, state, job, human):
    key = job["id"]
    title, _, effect, n, _ = (NATIONAL.get(a, {}) | COMMON | politics(a))[key]
    title = job.get("title", title)
    if key in COUPS:
        error = coup_reason(d,a)
        if error or not human:
            cp.notify(a, title + " отменён. " + (error or "Страна без игрока."))
            return
        state["active"] = job
        d.setdefault("civilOrders", {})[a] = dict(key=key, title=title, ideology=n)
        return
    if effect == "regime":
        state.setdefault("titles", {})[key] = title
        result = apply_regime(d, a, key, n)
    elif effect == "union":
        if not human:
            return
        try:
            result = offer(d, job["proposal"])
        except ValueError as exc:
            cp.notify(a, title + " отменён. " + str(exc))
            return
        if key == "one_china":
            import economy
            db.bump_state(a, d_stab=4)
            economy.invalidate()
            result += " Стабильность +4 п. п."
    elif effect == "stability":
        import economy
        db.bump_state(a, d_stab=n)
        economy.invalidate()
        result = f"Стабильность +{n} п. п."
    else:
        bonus = d["effects"].setdefault("focus", {}).setdefault(a, {})
        bonus[effect] = bonus.get(effect, 0) + n
        result = f"{LABEL[effect]} +{n}%"
    state.setdefault("done", []).append(key)
    if human:
        mapnews.record("domestic", a, title, cp.name(a) + " · " + result)
        cp.notify(a, title + ". " + result)


def tick(d):
    try:
        day = cp.now_rp().toordinal()
    except ValueError:
        return
    states = d.setdefault("focuses", {})
    orders = d.get("civilOrders", {})
    due = [a for a,s in states.items() if a not in orders and s.get("active",{}).get("end",day+1)<=day]
    if d.get("botFocusDay") == day and not due:
        return
    players = api.players_map()
    available = cp.available_states(d)
    for a in due:
        state = states[a]
        job = state.pop("active")
        if a not in available:
            cp.notify(a, job.get("title",job["id"]) + " отменён. Страна недоступна.")
            continue
        complete(d, a, state, job, a in players)
    if due:
        cp.invalidate()
    if d.get("botFocusDay") == day:
        return
    d["botFocusDay"] = day
    bots = (available & cp.ISO_RU.keys()) - players.keys() - d.get("civilWars", {}).keys()
    at_war = {k for pair in world.wars() for k in pair}
    coast = coastal_states()
    for a in sorted(bots):
        state = states.setdefault(a, {})
        if state.get("active") or state.get("exhausted"):
            continue
        choose_bot(d, a, state, day, a in at_war, db.get_state(a)["stability"], a in coast)
        if not state.get("active"):
            state["exhausted"] = True


def coastal_states():
    return {owner for pid,owner in ag.owners().items() if pid in coastal_ids()}


@lru_cache(maxsize=1)
def coastal_ids():
    import gzip, json
    from pathlib import Path
    with gzip.open(Path(__file__).with_name("simulation_map.json.gz"), "rt", encoding="utf8") as f:
        return frozenset(p["id"] for p in json.load(f)["provinces"] if p.get("coastal"))
