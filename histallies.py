"""
HISTALLIES.PY — исторические союзы по годам РП.

Реестр союзов (settings.alliances) и военные блоки (settings.blocs) должны
соответствовать эпохе: в 1937 году не может быть союза Британии с Германией
или Азербайджаном (которого тогда не существовало). Здесь хранится каталог
реальных союзов и синхронизация при /year, смене года и вайпе.
"""
import json
import logging

import database as db
import world
from histcountries import country_exists, to_iso

log = logging.getLogger(__name__)

SEED_KEY = "hist_alliances_seeded"
YEAR_KEY = "hist_alliances_year"

# (страна A, страна B, год начала, год конца включительно)
PAIRS = []


def _pair(a, b, y0, y1=9999):
    a, b = sorted((to_iso(str(a).upper()), to_iso(str(b).upper())))
    if a and b and a != b:
        PAIRS.append((a, b, int(y0), int(y1)))


def _team(y0, y1, *isos):
    """Все пары внутри коалиции/блока, существовавшей в указанные годы."""
    codes = [str(x).upper() for x in isos if x]
    for i in range(len(codes)):
        for j in range(i + 1, len(codes)):
            _pair(codes[i], codes[j], y0, y1)


# --- долгосрочные / постоянные союзы и договоры ---
_pair("GBR", "PRT", 1386)                  # англо-португальский союз
_pair("GBR", "FRA", 1904, 1940)            # Антанта / союзники до падения Франции
_pair("FRA", "RUS", 1892, 1917)            # франко-русский союз
_pair("GBR", "RUS", 1907, 1917)            # Антанта
_pair("GBR", "JPN", 1902, 1923)            # англо-японский союз
_pair("RUS", "MNG", 1921, 1991)
_pair("RUS", "IND", 1971)
_pair("RUS", "SYR", 1971)
_pair("CHN", "PRK", 1961)
_pair("CHN", "PAK", 1960)
_pair("VNM", "LAO", 1977)

# --- Первая мировая война ---
_team(1914, 1918, "GBR", "FRA", "RUS")
_team(1915, 1918, "GBR", "FRA", "RUS", "ITA")
_team(1917, 1918, "GBR", "FRA", "ITA", "USA")
_team(1914, 1918, "DEU", "AUT", "TUR")
_team(1915, 1918, "DEU", "AUT", "TUR", "BGR")

# --- межвоенный период ---
_pair("FRA", "POL", 1921, 1939)
_pair("FRA", "H_CZECHOSLOVAKIA", 1924, 1938)
_pair("FRA", "ROU", 1926, 1939)
_pair("FRA", "H_YUGOSLAVIA", 1927, 1940)
_team(1921, 1938, "H_CZECHOSLOVAKIA", "ROU", "H_YUGOSLAVIA")      # Малая Антанта
_pair("RUS", "FRA", 1935, 1939)
_pair("RUS", "H_CZECHOSLOVAKIA", 1935, 1939)
_team(1934, 1940, "TUR", "GRC", "ROU", "H_YUGOSLAVIA")            # Балканский пакт
_team(1934, 1940, "EST", "LVA", "LTU")                            # Балтийская Антанта
_pair("GBR", "EGY", 1936, 1952)
_pair("GBR", "IRQ", 1930, 1958)
_pair("DEU", "ITA", 1936, 1943)            # ось Берлин–Рим
_pair("DEU", "JPN", 1936, 1945)            # Антикоминтерновский пакт
_pair("ITA", "JPN", 1937, 1943)            # Италия присоединилась к пакту
_pair("JPN", "H_MANCHUKUO", 1932, 1945)

# --- Вторая мировая война ---
_pair("GBR", "POL", 1939, 1945)
_pair("RUS", "CHN", 1937, 1941)
_team(1941, 1945, "GBR", "USA", "RUS", "CHN")
_pair("GBR", "CAN", 1939, 1945)
_pair("GBR", "AUS", 1939, 1945)
_pair("GBR", "NZL", 1939, 1945)
_pair("GBR", "ZAF", 1939, 1945)
_team(1941, 1943, "HUN", "ROU", "BGR", "ITA")
_team(1941, 1944, "DEU", "HUN", "ROU", "BGR")
_pair("DEU", "FIN", 1941, 1944)
_pair("JPN", "THA", 1941, 1945)

# --- холодная война ---
_team(1955, 1989, "RUS", "POL", "HUN", "ROU", "BGR", "H_CZECHOSLOVAKIA", "H_GDR")  # ОВД
_pair("RUS", "CHN", 1950, 1966)
_pair("RUS", "PRK", 1948, 1991)
_pair("RUS", "VNM", 1978, 1991)
_pair("RUS", "CUB", 1960, 1991)
_pair("RUS", "AFG", 1978, 1989)
_pair("USA", "KOR", 1953)
_pair("USA", "JPN", 1951)
_pair("USA", "PHL", 1951)
_pair("USA", "AUS", 1951)
_pair("USA", "NZL", 1951, 1986)
_pair("USA", "TWN", 1954, 1979)
_pair("USA", "IRN", 1955, 1979)
_pair("USA", "PAK", 1954, 1979)
_pair("USA", "THA", 1954, 1977)
_pair("USA", "ISR", 1962)
_pair("USA", "SAU", 1945)

# --- после холодной войны ---
_pair("RUS", "BLR", 1994)
_pair("RUS", "ARM", 1992)
_pair("RUS", "KAZ", 1992)
_pair("RUS", "KGZ", 1992)
_pair("RUS", "TJK", 1992)
_pair("RUS", "CHN", 2001)
_pair("TUR", "AZE", 2010)


def _name(iso) -> str:
    try:
        from worldbank import ISO_RU
        return ISO_RU.get(str(iso or "").upper(), str(iso or ""))
    except Exception:
        return str(iso or "")


def _rp_year() -> int:
    try:
        from rptime import get_rp_datetime
        return int(get_rp_datetime().get("year") or 0)
    except Exception:
        return 0


def active_pairs(year) -> list:
    """Союзы, которые реально существовали в указанном году (с проверкой существования стран)."""
    try:
        y = int(year)
    except (TypeError, ValueError):
        return []
    out = set()

    def add(a, b):
        a, b = str(a or "").upper(), str(b or "").upper()
        if not a or not b or a == b:
            return
        if not (country_exists(a, y) and country_exists(b, y)):
            return
        out.add(tuple(sorted((a, b))))

    for a, b, y0, y1 in PAIRS:
        if y0 <= y <= y1:
            add(a, b)
    try:                                        # союзники сторон исторических войн этого года
        import histwars
        for spec in histwars.active_wars(y):
            for main, key in ((spec["a"], "a_allies"), (spec["b"], "b_allies")):
                group = [main] + list(spec.get(key) or [])
                for i in range(len(group)):
                    for j in range(i + 1, len(group)):
                        add(group[i], group[j])
    except Exception:
        log.debug("Не удалось добавить союзников исторических войн", exc_info=True)
    return sorted(out)


def _load_pairs() -> list:
    raw = world._load("alliances", [])
    out = set()
    if isinstance(raw, list):
        for p in raw:
            if isinstance(p, (list, tuple)) and len(p) >= 2:
                a, b = str(p[0] or "").upper(), str(p[1] or "").upper()
                if a and b and a != b:
                    out.add(tuple(sorted((a, b))))
    return sorted(out)


# ---------------------------------------------------------------------------
# ДИНАМИЧЕСКИЕ КОАЛИЦИИ ЭПОХИ
# ИИ-страна ведёт себя по истории — в любую эпоху, а не только в 1940-х. Если лидер обороняющейся
# стороны исторической войны (любой войны каталога этого года: Первая мировая, Вторая мировая,
# Корейская, Вьетнамская, Галф, Иракская…) — ИИ (им не играет человек), он автоматически принимает
# в свой альянс всех, на кого напал агрессор (кто с ним воюет), вместе с остальными союзниками по
# каталогу. Например, Британия в 1940-х берёт всех, на кого напал рейх, а Франция в 1917-м —
# всех, на кого напала Германия.
# ---------------------------------------------------------------------------

DYN_KEY = "hist_alliances_dynamic"


def _occupied() -> set:
    """Страны, которыми играют люди (их ИИ не разыгрывает)."""
    try:
        import aiwars
        return {str(c or "").upper() for c in aiwars.occupied() if c}
    except Exception:
        return set()


def _coalitions(year: int, wars=None, specs=None) -> list:
    """[(spec, victims)] — исторические войны года, где лидер обороны — ИИ, и жертвы агрессора."""
    try:
        y = int(year)
    except (TypeError, ValueError):
        return []
    if specs is None:
        try:
            import histwars
            specs = histwars.active_wars(y)
        except Exception:
            specs = []
    if not specs:
        return []
    if wars is None:
        wars = [tuple(p) for p in world.wars() if len(p) == 2]
    occ = _occupied()
    out = []
    for spec in specs:
        agg = str(spec.get("a") or "").upper()
        lead = str(spec.get("b") or "").upper()
        if not agg or not lead or lead in occ:
            continue                                     # лидером играет человек — он решает сам
        victims = []
        for x, z in wars:
            x, z = str(x).upper(), str(z).upper()
            if agg in (x, z):
                other = z if x == agg else x
                if other and other not in (agg, lead) and other not in victims:
                    victims.append(other)
        if victims:
            out.append((spec, victims))
    return out


def _clique(spec: dict, victims: list, y: int) -> list:
    """Все пары внутри коалиции: лидер + его союзники по каталогу + жертвы агрессора (существующие в году)."""
    side = [str(spec.get("b") or "").upper()]
    side += [str(c).upper() for c in (spec.get("b_allies") or [])]
    side += [str(v).upper() for v in victims]
    side = [c for c in dict.fromkeys(side) if c and country_exists(c, y)]
    out = set()
    for i in range(len(side)):
        for j in range(i + 1, len(side)):
            a, b = sorted((side[i], side[j]))
            if a != b:
                out.add((a, b))
    return sorted(out)


def coalition_pairs(year: int, wars=None, specs=None) -> list:
    """Динамические союзы эпохи (для отображения/проверок)."""
    try:
        y = int(year)
    except (TypeError, ValueError):
        return []
    out = set()
    for spec, victims in _coalitions(y, wars, specs):
        out.update(_clique(spec, victims, y))
    return sorted(out)


def ensure_coalitions(year=None) -> dict:
    """Применить динамические союзы эпохи и дописать жертв агрессора в союзники исторической войны.
    Вызывать через db.arun (или там, где уже идёт запись настроек)."""
    try:
        y = int(year or _rp_year() or 0)
    except (TypeError, ValueError):
        y = 0
    if not y:
        return {"year": 0, "pairs": [], "changed": False}
    try:
        import histwars
        specs = histwars.active_wars(y)
    except Exception:
        specs = []
    wars = [tuple(p) for p in world.wars() if len(p) == 2]
    coals = _coalitions(y, wars, specs)
    dyn = set()
    for spec, victims in coals:
        dyn.update(_clique(spec, victims, y))
    raw = world._load(DYN_KEY, [])
    old_dyn = set()
    if isinstance(raw, list):
        for p in raw:
            if isinstance(p, (list, tuple)) and len(p) == 2:
                old_dyn.add(tuple(sorted((str(p[0]).upper(), str(p[1]).upper()))))
    cur = set(_load_pairs())
    keep = (cur - old_dyn) | dyn
    new_pairs = dyn - old_dyn
    changed = False
    if keep != cur:
        db.set_setting("alliances", json.dumps([list(p) for p in sorted(keep)], ensure_ascii=False))
        changed = True
    if dyn != old_dyn:
        db.set_setting(DYN_KEY, json.dumps([list(p) for p in sorted(dyn)], ensure_ascii=False))
        changed = True
    occ = _occupied()
    for spec, victims in coals:                          # жертвы — в список союзников стороны исторической войны
        agg, lead = str(spec.get("a") or "").upper(), str(spec.get("b") or "").upper()
        al_a = [str(c).upper() for c in (spec.get("a_allies") or [])]
        al_b = [str(c).upper() for c in (spec.get("b_allies") or [])]
        for v in victims:
            v = str(v).upper()
            if v and v not in al_a and v not in al_b:
                al_b.append(v)
        if (agg, lead) in wars or (lead, agg) in wars:
            wa = world.war_allies()
            cur_al = wa.get(f"{agg}|{lead}") or wa.get(f"{lead}|{agg}") or {}
            if sorted(cur_al.get("a") or []) != sorted(al_a) or sorted(cur_al.get("b") or []) != sorted(al_b):
                world.set_allies(agg, lead, al_a, al_b)
                changed = True
        # симметрия: ИИ-агрессор подтягивает своих союзников по каталогу (ось) против новой жертвы
        if agg not in occ:
            join_a = [c for c in al_a if c not in occ]
            for v in victims:
                v = str(v).upper()
                if v in (agg, lead) or not ((agg, v) in wars or (v, agg) in wars):
                    continue
                want_a = [c for c in join_a if c != v]
                want_b = [v] + [c for c in list(dict.fromkeys(al_a + al_b)) if c not in (v, agg) and c not in want_a]
                wa = world.war_allies()
                cur_al = wa.get(f"{agg}|{v}") or wa.get(f"{v}|{agg}") or {}
                if sorted(cur_al.get("a") or []) != sorted(want_a) or sorted(cur_al.get("b") or []) != sorted(want_b):
                    world.set_allies(agg, v, want_a, want_b)
                    changed = True
        # уведомить игроков, чью страну ИИ-лидер только что взял в союзники
        for v in victims:
            v = str(v).upper()
            if v not in occ:
                continue
            pair = tuple(sorted((lead, v)))
            if pair not in new_pairs:
                continue
            text = (f"🛡 <b>{_name(lead)}</b> (ИИ) берёт <b>{_name(v)}</b> в союзники против "
                    f"<b>{_name(agg)}</b> — вы теперь в одной коалиции.")
            for rec in world._load("mycountry", {}).items():
                try:
                    uid = int(rec[0])
                except (TypeError, ValueError):
                    continue
                if str(rec[1] or "").upper() == v:
                    _queue_notification(uid, text)
    return {"year": y, "pairs": sorted(dyn), "changed": changed}


def _queue_notification(uid: int, text: str):
    """Положить уведомление игроку в очередь (отправит flush_notifications из тика)."""
    raw = world._load("coalition_notify", [])
    rows = [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []
    if len(rows) >= 50:
        rows = rows[-50:]
    rows.append({"uid": int(uid), "text": str(text)[:500]})
    db.set_setting("coalition_notify", json.dumps(rows, ensure_ascii=False))


async def flush_notifications(bot) -> int:
    """Отправить игрокам отложенные уведомления о коалициях (вызывать из events.tick)."""
    raw = world._load("coalition_notify", [])
    if not isinstance(raw, list) or not raw:
        return 0
    sent = 0
    for rec in raw:
        if not isinstance(rec, dict):
            continue
        uid, text = rec.get("uid"), str(rec.get("text") or "")
        if not uid or not text or bot is None:
            continue
        try:
            await bot.send_message(chat_id=int(uid), text=text, parse_mode="HTML")
            sent += 1
        except Exception:
            log.debug("Не удалось отправить уведомление о коалиции %s", uid, exc_info=True)
    db.set_setting("coalition_notify", "[]")
    return sent


def is_historical_pair(a, b, year=None) -> bool:
    y = int(year or _rp_year() or 0)
    if not y:
        return True
    return tuple(sorted((str(a or "").upper(), str(b or "").upper()))) in set(active_pairs(y))


def sync(year: int, reset: bool = False) -> dict:
    """Синхронизировать реестр союзов и блоков с годом РП. Вызывать через db.arun."""
    y = int(year)
    desired = active_pairs(y)
    old = _load_pairs()
    year_changed = db.get_setting(YEAR_KEY) != str(y)
    hard_reset = bool(reset)
    if hard_reset:
        keep = list(desired)                 # при вайпе/смене года — только исторические союзы эпохи
    else:
        valid_old = [p for p in old if country_exists(p[0], y) and country_exists(p[1], y)]
        keep = sorted(set(desired) | set(valid_old))
    added = [p for p in keep if p not in old]
    removed = [p for p in old if p not in keep]
    db.set_setting("alliances", json.dumps([list(p) for p in keep], ensure_ascii=False))
    db.set_setting(SEED_KEY, json.dumps([list(p) for p in desired], ensure_ascii=False))
    db.set_setting(YEAR_KEY, str(y))
    try:
        ensure_coalitions(y)                 # динамические коалиции эпохи (ИИ-лидер принимает жертв агрессора)
    except Exception:
        log.exception("Не удалось применить коалиции эпохи %s", y)
    keep = _load_pairs()
    added = [p for p in keep if p not in old]
    removed = [p for p in old if p not in keep]
    try:
        import blocs
        blocs.sync_year(y, reset=hard_reset)
    except Exception:
        log.exception("Не удалось синхронизировать блоки с годом %s", y)
    return {"year": y, "alliances": keep, "added": added, "removed": removed,
            "reset": hard_reset, "desired": desired}


def seed(year=None) -> dict:
    """Дописать в УЖЕ ИДУЩУЮ партию исторические союзы, гарантии и блоки этого года — БЕЗ ОТКАТА:
    ничего не удаляем (союзы и договоры, заключённые игроками, остаются), только добавляем недостающее.
    Возвращает {'year', 'added': [(a, b)], 'guarantees': {...}}."""
    try:
        y = int(year or _rp_year() or 0)
    except (TypeError, ValueError):
        y = 0
    if not y:
        return {"year": 0, "added": []}
    wars = {frozenset(p) for p in world.wars() if len(p) == 2}
    desired = {p for p in active_pairs(y) if frozenset(p) not in wars}      # не «союз» тех, кто уже воюет
    cur = set(_load_pairs())
    add = sorted(desired - cur)
    if add:
        tracked={tuple(p) for p in json.loads(db.get_setting(SEED_KEY) or "[]")}
        db.set_setting(SEED_KEY,json.dumps(sorted(tracked | set(add))))
        db.set_setting("alliances", json.dumps([list(p) for p in sorted(cur | desired)], ensure_ascii=False))
    out = {"year": y, "added": add}
    try:
        import histguarantees
        out["guarantees"] = histguarantees.seed(y)
    except Exception:
        log.exception("Не удалось применить исторические гарантии %s года", y)
    try:
        import blocs
        blocs.sync_year(y, reset=False)                  # НАТО по году вступления (если ещё не создан)
    except Exception:
        log.exception("Не удалось применить блоки %s года", y)
    return out


def tick():
    """Автосинхронизация при смене года РП (вызывается из events.tick).
    Исторические союзы, гарантии и блоки эпохи дописываются без отката — даже если исторический
    режим выключен (иначе в идущей партии вообще не было бы союзов и гарантий). Динамические
    коалиции (Британия-ИИ берёт в союзники всех, на кого напал рейх) — при включённой истории."""
    try:
        y = _rp_year()
        if not y:
            return
        seed(y)
        if db.get_setting("history_on") != "on":
            return
        if db.get_setting(YEAR_KEY) != str(y):
            sync(y, reset=False)
        else:
            ensure_coalitions(y)
    except Exception:
        log.exception("Исторические союзы: тик не удался")
