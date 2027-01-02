"""
HISTCOUNTRIES.PY — исторические страны, клики и государства для распознавания в тексте.

Формат: (код, название для вывода, год_от, год_до, (алиасы...)).
Алиасы работают только в свой исторический период (год РП или год в скобках текста).
Современные страны из worldbank.COUNTRIES продолжают работать всегда.
"""

HIST_COUNTRIES = [
    # --- Китай: клики и государства ---
    ("H_GUANGXI_CLIQUE", "Гуансийская клика", 1916, 1949,
     ("гуансийская клика", "новая гуансийская клика", "клика гуанси", "гуансийская группировка",
      "гуанси", "guangxi clique", "new guangxi clique")),
    ("H_YUNNAN_CLIQUE", "Юньнаньская клика", 1916, 1949,
     ("юньнаньская клика", "клика юньнань", "юньнань", "yunnan clique")),
    ("H_SICHUAN_CLIQUE", "Сычуаньская клика", 1916, 1949,
     ("сычуаньская клика", "клика сычуань", "сычуань", "sichuan clique")),
    ("H_SHANXI_CLIQUE", "Шаньсийская клика", 1911, 1949,
     ("шаньсийская клика", "клика шаньси", "шаньси", "shanxi clique")),
    ("H_FENGTIAN_CLIQUE", "Фэнтяньская клика", 1911, 1928,
     ("фэнтяньская клика", "клика фэнтянь", "мукденская клика", "фэнтянь", "fengtian clique")),
    ("H_ZHILI_CLIQUE", "Чжилийская клика", 1916, 1928,
     ("чжилийская клика", "клика чжили", "чжили", "zhili clique")),
    ("H_ANHUI_CLIQUE", "Аньхойская клика", 1916, 1925,
     ("аньхойская клика", "клика аньхой", "аньхой", "anhui clique")),
    ("H_MA_CLIQUE", "Ма-клика", 1911, 1949,
     ("ма-клика", "клика ма", "ма клика", "ma clique")),
    ("H_XINJIANG_CLIQUE", "Синьцзянская клика", 1912, 1944,
     ("синьцзянская клика", "клика синьцзян", "синьцзян", "xinjiang clique")),
    ("H_MANCHUKUO", "Маньчжоу-го", 1932, 1945,
     ("маньчжоу-го", "маньчжоуго", "маньчжурия", "manchukuo")),
    ("H_MENGJIANG", "Мэнцзян", 1936, 1945, ("мэнцзян", "менцзян", "mengjiang")),
    ("H_CHINESE_WARLORDS", "Китайские милитаристы", 1916, 1949,
     ("китайские милитаристы", "клики китая", "chinese warlords")),
    ("H_REPUBLIC_OF_CHINA", "Китайская республика", 1912, 1949,
     ("китайская республика", "republic of china")),
    ("H_QING_EMPIRE", "Цинская империя", 1900, 1912,
     ("цинская империя", "империя цин", "qing empire")),

    # --- Россия и СССР ---
    ("H_RUSSIAN_EMPIRE", "Российская империя", 1900, 1917,
     ("российская империя", "russian empire")),
    ("H_USSR", "СССР", 1922, 1991,
     ("ссср", "советский союз", "союз советских социалистических республик",
      "soviet union", "ussr")),
    ("H_RSFSR", "РСФСР", 1917, 1991, ("рсфср", "rsfsr")),

    # --- Европа ---
    ("H_AUSTRO_HUNGARY", "Австро-Венгрия", 1867, 1918,
     ("австро-венгрия", "австро венгрия", "austria-hungary", "austro-hungarian empire")),
    ("H_CZECHOSLOVAKIA", "Чехословакия", 1918, 1992, ("чехословакия", "czechoslovakia")),
    ("H_YUGOSLAVIA", "Югославия", 1918, 2003,
     ("югославия", "королевство югославия", "сфрю", "yugoslavia")),
    ("H_PRUSSIA", "Пруссия", 1900, 1947, ("пруссия", "prussia")),
    ("H_GDR", "ГДР", 1949, 1990,
     ("гдр", "восточная германия", "германская демократическая республика", "gdr", "east germany")),
    ("H_VICHY_FRANCE", "Вишистская Франция", 1940, 1944,
     ("вишистская франция", "режим виши", "виши", "vichy france")),
    ("H_ITALIAN_SOCIAL", "Итальянская социальная республика", 1943, 1945,
     ("итальянская социальная республика", "республика сало", "italian social republic")),
    ("H_NDH", "Независимое государство Хорватия", 1941, 1945,
     ("независимое государство хорватия", "ндх хорватия")),
    ("H_KINGDOM_HUNGARY", "Королевство Венгрия", 1920, 1946,
     ("королевство венгрия", "венгерское королевство")),
    ("H_KINGDOM_ROMANIA", "Королевство Румыния", 1881, 1947,
     ("королевство румыния",)),
    ("H_KINGDOM_BULGARIA", "Королевство Болгария", 1908, 1946,
     ("королевство болгария", "царство болгария")),
    ("H_KINGDOM_SERBIA", "Королевство Сербия", 1882, 1918, ("королевство сербия",)),
    ("H_KINGDOM_GREECE", "Королевство Греция", 1900, 1974, ("королевство греция",)),
    ("H_KINGDOM_ITALY", "Королевство Италия", 1861, 1946,
     ("королевство италия", "фашистская италия", "итальянская империя", "kingdom of italy")),
    ("H_WEIMAR", "Веймарская республика", 1919, 1933,
     ("веймарская республика", "веймарская германия", "weimar republic")),
    ("H_THIRD_REICH", "Третий рейх", 1933, 1945,
     ("третий рейх", "нацистская германия", "германский рейх", "third reich", "nazi germany")),
    ("H_GERMAN_EMPIRE", "Германская империя", 1871, 1918,
     ("германская империя", "кайзеровская германия", "german empire")),
    ("H_OTTOMAN", "Османская империя", 1900, 1922,
     ("османская империя", "оттоманская империя", "османское государство", "ottoman empire")),
    ("H_FRANCO_SPAIN", "Франкистская Испания", 1939, 1975,
     ("франкистская испания", "режим франко", "francoist spain")),
    ("H_REPUBLIC_SPAIN", "Испанская республика", 1931, 1939,
     ("испанская республика", "вторая испанская республика", "spanish republic")),

    # --- Азия, Ближний Восток, Африка ---
    ("H_BRITISH_RAJ", "Британская Индия", 1858, 1947,
     ("британская индия", "британский радж", "british raj", "british india")),
    ("H_DUTCH_EAST_INDIES", "Голландская Ост-Индия", 1800, 1949,
     ("голландская ост-индия", "нидерландская ост-индия", "голландская индия", "dutch east indies")),
    ("H_FRENCH_INDOCHINA", "Французский Индокитай", 1887, 1954,
     ("французский индокитай", "индокитай", "french indochina")),
    ("H_COCHIN_CHINA", "Кохинхина", 1862, 1954, ("кохинхина", "cochin china")),
    ("H_ANNAM", "Аннам", 1884, 1945, ("аннам", "annam")),
    ("H_TONKIN", "Тонкин", 1884, 1945, ("тонкин", "tonkin")),
    ("H_BRITISH_BURMA", "Британская Бирма", 1824, 1948, ("британская бирма",)),
    ("H_CEYLON", "Цейлон", 1948, 1972, ("цейлон", "доминион цейлон", "ceylon")),
    ("H_SIAM", "Сиам", 1900, 1939, ("сиам", "siam")),
    ("H_PERSIA", "Персия", 1900, 1935, ("персия", "persia")),
    ("H_MESOPOTAMIA", "Месопотамия", 1920, 1932,
     ("месопотамия", "британская месопотамия", "mandatory iraq")),
    ("H_MANDATORY_PALESTINE", "Мандатная Палестина", 1920, 1948,
     ("мандатная палестина", "подмандатная палестина", "британская палестина", "mandatory palestine")),
    ("H_TRANSJORDAN", "Трансиордания", 1921, 1946,
     ("трансиордания", "эмират трансиордания", "transjordan")),
    ("H_KINGDOM_EGYPT", "Королевство Египет", 1922, 1953,
     ("королевство египет", "kingdom of egypt")),
    ("H_KINGDOM_LIBYA", "Королевство Ливия", 1951, 1969, ("королевство ливия",)),
    ("H_ITALIAN_LIBYA", "Итальянская Ливия", 1912, 1947,
     ("итальянская ливия", "итальянская северная африка")),
    ("H_ITALIAN_SOMALILAND", "Итальянское Сомали", 1889, 1960,
     ("итальянское сомали", "italian somaliland")),
    ("H_BRITISH_SOMALILAND", "Британское Сомали", 1884, 1960,
     ("британское сомали", "british somaliland")),
    ("H_FRENCH_SOMALILAND", "Французское Сомали", 1896, 1977,
     ("французское сомали", "french somaliland")),
    ("H_ABYSSINIA", "Абиссиния", 1900, 1941,
     ("абиссиния", "эфиопская империя", "abyssinia")),
    ("H_BELGIAN_CONGO", "Бельгийское Конго", 1908, 1960,
     ("бельгийское конго", "конго-леопольдвиль", "belgian congo")),
    ("H_ZAIRE", "Заир", 1971, 1997, ("заир", "zaire")),
    ("H_NORTHERN_RHODESIA", "Северная Родезия", 1924, 1964,
     ("северная родезия", "northern rhodesia")),
    ("H_SOUTHERN_RHODESIA", "Южная Родезия", 1923, 1980,
     ("южная родезия", "southern rhodesia")),
    ("H_RHODESIA", "Родезия", 1965, 1979, ("родезия", "rhodesia")),
    ("H_NYASALAND", "Ньясаленд", 1907, 1964, ("ньясаленд", "nyasaland")),
    ("H_TANGANYIKA", "Танганьика", 1916, 1964, ("танганьика", "tanganyika")),
    ("H_GOLD_COAST", "Золотой Берег", 1900, 1957, ("золотой берег", "gold coast")),
    ("H_UPPER_VOLTA", "Верхняя Вольта", 1919, 1984, ("верхняя вольта", "upper volta")),
    ("H_DAHOMEY", "Дагомея", 1900, 1975, ("дагомея", "dahomey")),
    ("H_ANGLO_EGYPTIAN_SUDAN", "Англо-Египетский Судан", 1899, 1956,
     ("англо-египетский судан", "англо египетский судан", "anglo-egyptian sudan")),
    ("H_FRENCH_WEST_AFRICA", "Французская Западная Африка", 1895, 1958,
     ("французская западная африка", "french west africa")),
    ("H_FRENCH_EQUATORIAL_AFRICA", "Французская Экваториальная Африка", 1910, 1958,
     ("французская экваториальная африка", "french equatorial africa")),
    ("H_DOMINION_NEWFOUNDLAND", "Доминион Ньюфаундленд", 1907, 1949,
     ("доминион ньюфаундленд", "ньюфаундленд", "newfoundland")),
]

# --- Исторический код (H_…) → современный ISO: та же страна под старым названием/формой ---
# «Королевство Румыния» — это Румыния (ROU): игроки и анкеты привязываются к современному ISO,
# у которого есть экономика (World Bank) и провинции на карте мини-приложения.
# Отдельные исчезнувшие государства (Маньчжоу-го, клики и т.п.) сюда НЕ входят — они остаются
# самостоятельными историческими акторами.
HIST_TO_ISO = {
    "H_REPUBLIC_OF_CHINA": "CHN", "X_КНР": "CHN", "X_КИТАЙ": "CHN",
    "X_КИТАЙСКАЯ_НАРОДНАЯ_РЕСПУБЛИКА": "CHN", "X_КИТАЙСКАЯ_РЕСПУБЛИКА": "CHN",
    "X_ТРЕТИЙ_РЕЙХ": "DEU", "X_РЕЙХ": "DEU", "X_ГЕРМАНИЯ": "DEU",
    "X_АБИССИНИЯ": "ETH", "X_ЭФИОПИЯ": "ETH",
    # эти три актора в мини-приложении и в экономике идут под своими кодами карты:
    # Югославия = SRB (в ранних эпохах так и называется «Югославия»), Чехословакия = CZE, ГДР = DDR
    "H_YUGOSLAVIA": "SRB", "H_CZECHOSLOVAKIA": "CZE", "H_GDR": "DDR",
    "H_KINGDOM_ROMANIA": "ROU", "H_KINGDOM_BULGARIA": "BGR", "H_KINGDOM_HUNGARY": "HUN",
    "H_KINGDOM_GREECE": "GRC", "H_KINGDOM_SERBIA": "SRB", "H_KINGDOM_ITALY": "ITA",
    "H_KINGDOM_EGYPT": "EGY", "H_KINGDOM_LIBYA": "LBY",
    "H_ABYSSINIA": "ETH", "H_PERSIA": "IRN", "H_SIAM": "THA", "H_CEYLON": "LKA",
    "H_ZAIRE": "COD", "H_BELGIAN_CONGO": "COD", "H_BRITISH_BURMA": "MMR",
    "H_MESOPOTAMIA": "IRQ", "H_TRANSJORDAN": "JOR", "H_NYASALAND": "MWI",
    "H_TANGANYIKA": "TZA", "H_GOLD_COAST": "GHA", "H_UPPER_VOLTA": "BFA",
    "H_DAHOMEY": "BEN", "H_RHODESIA": "ZWE", "H_NORTHERN_RHODESIA": "ZMB",
    "H_SOUTHERN_RHODESIA": "ZWE",
    "H_RUSSIAN_EMPIRE": "RUS", "H_USSR": "RUS", "H_RSFSR": "RUS",
    "КАЗАХСКАЯ ССР": "KAZ", "КАЗАХСТАНСКАЯ ССР": "KAZ", "H_KAZAKH_SSR": "KAZ",
    "H_WEIMAR": "DEU", "H_THIRD_REICH": "DEU", "H_GERMAN_EMPIRE": "DEU", "H_PRUSSIA": "DEU",
    "H_VICHY_FRANCE": "FRA", "H_ITALIAN_SOCIAL": "ITA", "H_FRANCO_SPAIN": "ESP",
    "H_REPUBLIC_SPAIN": "ESP", "H_OTTOMAN": "TUR",
}


def to_iso(code: str) -> str:
    """Исторический код (H_…) → современный ISO, если это та же страна/правопреемник."""
    code = str(code or "").strip().upper()
    return HIST_TO_ISO.get(code, code)


def country_records(records):
    """Чтение старых ключей без перезаписи базы. Прямая запись ISO приоритетна."""
    out = {}
    for key, record in records.items():
        iso = to_iso(key)
        if iso and (iso not in out or key == iso):
            out[iso] = record
    return out


# --- годы существования современных государств (для союзов и событий по эпохе) ---
# Если кода нет в таблице — считаем, что страна существует (в т.ч. выдуманные страны РП).
FIRST_YEAR = {
    # постсоветские
    "AZE": 1991, "ARM": 1991, "KAZ": 1991, "KGZ": 1991, "TJK": 1991, "TKM": 1991, "UZB": 1991,
    "UKR": 1991, "BLR": 1991, "MDA": 1991, "GEO": 1991, "EST": 1991, "LVA": 1991, "LTU": 1991,
    # постъюгославские и Чехия/Словакия
    "CZE": 1993, "SVK": 1993, "SVN": 1991, "HRV": 1991, "BIH": 1992, "MKD": 1991,
    "SRB": 2006, "MNE": 2006,
    # Европа/Азия
    "FIN": 1917, "POL": 1918, "IRL": 1922, "CYP": 1960, "MLT": 1964,
    "BGD": 1971, "PAK": 1947, "IND": 1947, "LKA": 1948, "MMR": 1948, "MDV": 1965,
    "ISR": 1948, "JOR": 1946, "LBN": 1943, "SYR": 1946, "IRQ": 1932, "SAU": 1932,
    "KWT": 1961, "BHR": 1971, "QAT": 1971, "ARE": 1971, "OMN": 1650,
    "PRK": 1948, "KOR": 1948, "IDN": 1945, "PHL": 1946, "VNM": 1945,
    "KHM": 1953, "LAO": 1953, "MYS": 1957, "SGP": 1965, "BRN": 1984, "TLS": 2002,
    # Ближний Восток/Африка
    "EGY": 1922, "LBY": 1951, "TUN": 1956, "MAR": 1956, "DZA": 1962, "SDN": 1956,
    "ERI": 1993, "SSD": 2011, "ETH": 0, "SOM": 1960, "DJI": 1977,
    "GHA": 1957, "GIN": 1958, "MLI": 1960, "SEN": 1960, "NGA": 1960, "CIV": 1960,
    "NER": 1960, "BFA": 1960, "BEN": 1960, "TGO": 1960, "CMR": 1960, "CAF": 1960,
    "TCD": 1960, "COG": 1960, "COD": 1960, "GAB": 1960, "MRT": 1960, "KEN": 1963,
    "UGA": 1962, "TZA": 1964, "RWA": 1962, "BDI": 1962, "AGO": 1975, "MOZ": 1975,
    "ZMB": 1964, "MWI": 1964, "ZWE": 1980, "BWA": 1966, "NAM": 1990, "ZAF": 1910,
    "GNQ": 1968, "GNB": 1974, "CPV": 1975, "STP": 1975, "GMB": 1965,
    # Америка/Океания
    "JAM": 1962, "TTO": 1962, "GUY": 1966, "SUR": 1975, "BLZ": 1981, "BHS": 1973,
    "BRB": 1966, "GRD": 1974, "LCA": 1979, "VCT": 1979, "DMA": 1978, "ATG": 1981,
    "KNA": 1983, "FJI": 1970, "PNG": 1975, "SLB": 1978, "VUT": 1980, "WSM": 1962,
    "NRU": 1968, "TON": 1970, "TUV": 1978, "KIR": 1979, "MHL": 1986, "FSM": 1986,
    "PLW": 1994, "NZL": 1907, "AUS": 1901, "CAN": 1867,
}
# государства с перерывом в существовании
RANGES = {
    "EST": ((1918, 1940), (1991, 9999)),
    "LVA": ((1918, 1940), (1991, 9999)),
    "LTU": ((1918, 1940), (1991, 9999)),
}


def _hist_range_ok(code: str, y: int) -> bool:
    """Годы существования исторического актора (H_…)."""
    for hcode, _name, y0, y1, _aliases in HIST_COUNTRIES:
        if hcode == code:
            return int(y0) <= y <= int(y1)
    return True


# коды, которые теперь сводятся к современному ISO, но исторически существовали под H_-акторами:
# Сербия/Югославия — H_KINGDOM_SERBIA (1882–1918) и H_YUGOSLAVIA (1918–2003), Чехия — H_CZECHOSLOVAKIA,
# ГДР — H_GDR (в мини-приложении и экономике они идут как SRB / CZE / DDR)
HIST_ALIAS_RANGES = {
    "SRB": ("H_KINGDOM_SERBIA", "H_YUGOSLAVIA"),
    "CZE": ("H_CZECHOSLOVAKIA",),
    "DDR": ("H_GDR",),
}


def campaign_year(year):
    """Год политической карты для продолжающейся партии.
    Пока границы мира стоят на годе старта (исторический режим выключен) — год обрезается стартом.
    Но если мир уже перешёл на границы другого года (campaign_map_year), год не обрезаем:
    в 1991-м Украина и Казахстан — отдельные страны, а не «как в 1936-м»."""
    import database as db
    y = int(year)
    raw = db.get_setting("rp_start_year")
    if not (raw and str(raw).isdigit()) or db.get_setting("history_on") == "on":
        return y
    start = int(raw)
    moved = db.get_setting("campaign_map_year")
    if moved and str(moved).isdigit() and int(moved) != start:
        return y
    return min(y, start)


def country_exists(iso: str, year=None) -> bool:
    """Существовала ли страна (код ISO или H_…) в указанном году РП. Без года — не фильтруем."""
    iso = str(iso or "").upper()
    if not iso:
        return False
    if year is None:
        try:
            from rptime import get_rp_datetime
            year = get_rp_datetime().get("year")
        except Exception:
            year = None
    try:
        y = int(year or 0)
    except (TypeError, ValueError):
        y = 0
    if not y:
        return True
    import database as db
    if iso in _released(db.get_setting("campaign_state")):
        return True
    y = campaign_year(y)
    if iso.startswith("H_"):
        return _hist_range_ok(iso, y)
    aliases = HIST_ALIAS_RANGES.get(iso)
    if aliases:                                          # исторические акторы, сведённые к этому ISO
        if any(_hist_range_ok(a, y) for a in aliases):
            return True
        if iso not in FIRST_YEAR and iso not in RANGES:
            return False                                 # код есть только как исторический актор (напр. DDR)
    if iso in RANGES:
        return any(int(a) <= y <= int(b) for a, b in RANGES[iso])
    return y >= int(FIRST_YEAR.get(iso, 0))


from functools import lru_cache


@lru_cache(maxsize=1)
def _released(raw):
    import json
    try:
        return frozenset(json.loads(raw or "{}").get("released",{}))
    except (ValueError,AttributeError):
        return frozenset()


@lru_cache(maxsize=1)
def _campaign_names(raw):
    import json
    try:
        return {k:v["name"] for k,v in json.loads(raw or "{}").get("identities",{}).items() if v.get("name")}
    except ValueError:
        return {}


def campaign_name(iso, year):
    import database as db
    from worldbank import ISO_RU
    custom=_campaign_names(db.get_setting("campaign_state")).get(to_iso(iso))
    if custom:
        return custom
    code = to_iso(iso)
    y = campaign_year(year)
    if code=="KAZ" and 1936<=y<=1991 and not country_exists("KAZ",year):
        return "Казахская ССР"
    if code == "SRB" and 1918 <= y <= 2003:
        return "Югославия"
    if code == "CZE" and 1918 <= y <= 1992:
        return "Чехословакия"
    if code == "RUS" and 1922 <= y <= 1991:
        return "СССР"
    return ISO_RU.get(code, code)


def era_note(year) -> str:
    """Строгая инструкция эпохи для вердиктов, ответов стран и военных сводок."""
    try:
        y = int(year or 0)
    except (TypeError, ValueError):
        y = 0
    if not y:
        return ("Год РП не задан: соблюдай историческую эпоху из контекста и не используй современные технологии, "
                "страны, организации и события, которых не было в описываемое время.")
    base = (f"Год РП {y}. Учитывай доступные технологии и логистику эпохи. "
            "История партии самостоятельна. Государства, границы, войны, оккупации и союзы "
            "устанавливаются по данным партии. Дата сама по себе ничего из этого не доказывает.")
    if y < 1920:
        extra = (" Транспорт и связь начала XX века: паровозы, телеграф, ранняя авиация; нет ядерного оружия, "
                 "компьютеров, интернета, смартфонов и космических спутников.")
    elif y <= 1945:
        extra = (" Межвоенная/военная эпоха: поршневая авиация, танки и артиллерия 1920–40-х; ядерное оружие "
                 "существует только с 1945 года; нет компьютеров, интернета, смартфонов и космических спутников.")
    elif y <= 1991:
        extra = (" Эпоха холодной войны: ядерное оружие, реактивная авиация, ранние ЭВМ; нет современного интернета "
                 "и смартфонов.")
    elif y <= 2008:
        extra = " Интернет и мобильная связь начала 2000-х."
    else:
        extra = " Не используй технологии из будущего."
    return base + extra
