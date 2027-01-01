"""
HISTGUARANTEES.PY — исторические гарантии безопасности по годам РП.

Гарантия — обещание вступиться за страну, если на неё нападут (campaign.register поднимает
гаранта в войну, aiwars.allies_of считает его защитником). Раньше гарантии выдавались только
игроками (guarantees.py) или ИИ-Британией по заявке, поэтому, например, США никак не были
связаны с Тайванем. Здесь — каталог реальных гарантий и их посев в текущую партию БЕЗ ОТКАТА:
выданные игроками гарантии не трогаются, исторические добавляются/снимаются по году.
"""
import logging
import time

import database as db
import world
from histcountries import country_exists

log = logging.getLogger(__name__)

# (гарант, кому гарантия, с какого года, по какой включительно)
GUARANTEES = [
    # --- Британия ---
    ("GBR", "BEL", 1839, 1939),          # Лондонский договор 1839 г. («клочок бумаги»)
    ("GBR", "POL", 1939, 1945),          # англо-польский договор о взаимопомощи 25.08.1939
    ("GBR", "ROU", 1939, 1941),          # гарантии Румынии, апрель 1939
    ("GBR", "GRC", 1939, 1941),          # гарантии Греции, апрель 1939
    ("GBR", "TUR", 1939, 1945),          # англо-франко-турецкий договор, октябрь 1939
    ("GBR", "CYP", 1960, 9999),          # договор о гарантиях Кипра 1960 (Британия, Греция, Турция)
    ("GRC", "CYP", 1960, 9999),
    ("TUR", "CYP", 1960, 9999),
    ("GBR", "MYS", 1971, 9999),          # соглашение о пятисторонней обороне (FPDA) 1971
    ("GBR", "SGP", 1971, 9999),
    ("AUS", "MYS", 1971, 9999),
    ("NZL", "SGP", 1971, 9999),
    # --- США ---
    ("USA", "TWN", 1950, 9999),          # 7-й флот в Тайваньском проливе (1950), договор 1954, Закон о Тайване 1979
    ("USA", "JPN", 1951, 9999),          # договор безопасности 1951
    ("USA", "PHL", 1951, 9999),          # договор о взаимной обороне 1951
    ("USA", "AUS", 1951, 9999),          # АНЗЮС 1951
    ("USA", "NZL", 1951, 9999),
    ("USA", "KOR", 1953, 9999),          # договор о взаимной обороне 1953
    ("USA", "THA", 1954, 1977),          # СЕАТО
    ("USA", "PAK", 1954, 1979),          # СЕАТО/СЕНТО
    ("USA", "IRN", 1955, 1979),          # СЕНТО (Багдадский пакт)
    ("USA", "ISR", 1962, 9999),
    # --- Китай и Россия ---
    ("CHN", "PRK", 1961, 9999),          # договор о дружбе, сотрудничестве и взаимопомощи 1961
    ("RUS", "MNG", 1921, 1991),          # договор с Монголией 1921
    ("RUS", "SYR", 1980, 9999),          # договор о дружбе и сотрудничестве 1980
]

STATE_KEY = "guarantees_state"
YEAR_KEY = "hist_guarantees_year"


def _rp_year() -> int:
    try:
        from rptime import get_rp_datetime
        return int(get_rp_datetime().get("year") or 0)
    except Exception:
        return 0


def active(year) -> list:
    """Гарантии, которые действовали в этом году: [(гарант, кому)] — обе страны должны существовать."""
    try:
        y = int(year)
    except (TypeError, ValueError):
        return []
    out = []
    for by, target, y0, y1 in GUARANTEES:
        if not (y0 <= y <= y1):
            continue
        if not (country_exists(by, y) and country_exists(target, y)):
            continue
        if (by, target) not in out:
            out.append((by, target))
    return out


def since(by, target) -> int:
    """С какого года действует гарантия (для записи в реестре)."""
    for a, b, y0, _y1 in GUARANTEES:
        if a == by and b == target:
            return y0
    return 0


def seed(year=None) -> dict:
    """Внести исторические гарантии года в действующие, не трогая выданные игроками (без отката).
    Возвращает {'year', 'added': [(гарант, кому)], 'removed': [кому]}."""
    import guarantees
    try:
        y = int(year or _rp_year() or 0)
    except (TypeError, ValueError):
        y = 0
    if not y:
        return {"year": 0, "added": [], "removed": []}
    grouped = {}
    wars = {frozenset(p) for p in world.wars() if len(p) == 2}
    for by, target in active(y):
        if frozenset((by, target)) in wars:              # гарант и подопечный уже воюют — гарантия не про них
            continue
        grouped.setdefault(target, []).append(by)
    state = guarantees._state()
    given = state.setdefault("given", {})
    added, removed, changed = [], [], False
    for target, rec in list(given.items()):
        if isinstance(rec, dict) and rec.get("history") and target not in grouped:
            given.pop(target, None)
            removed.append(target)
            changed = True
    for target, guarantors in grouped.items():
        rec = given.get(target)
        if rec and not (isinstance(rec, dict) and rec.get("history")):
            continue                                   # гарантию дал игрок — её не переписываем
        started = since(guarantors[0], target) or y
        same = (isinstance(rec, dict) and rec.get("by") == guarantors[0]
                and list(rec.get("also") or []) == guarantors[1:] and rec.get("year") == started)
        if same:
            continue
        if not rec:
            added.append((guarantors[0], target))
        given[target] = {"by": guarantors[0], "also": guarantors[1:], "year": started,
                         "ts": time.time(), "history": True}
        changed = True
    if changed:
        guarantees._save(state)
        db.set_setting(YEAR_KEY, str(y))
    return {"year": y, "added": added, "removed": removed}
