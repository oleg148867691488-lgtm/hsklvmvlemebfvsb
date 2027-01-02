"""
ECONOMY.PY — РП-экономика: база World Bank + события, действия и войны.

Стартовые показатели фиксируются по году базы. До 1960 года используются
исторические оценки, с 1960 года — World Bank. Для партии календарь сам
по себе не увеличивает ВВП, население или армию. Влияют события и решения.

Модуль не отправляет сообщения: только считает и форматирует текст. Панель и кнопки — в ui.py.
"""
import asyncio
from histcountries import campaign_name, country_exists, to_iso
import logging
import math
import re
import time
from datetime import date, datetime

import config as C
import database as db
import resources
import society
import world
from rptime import get_rp_datetime
from textutils import esc

log = logging.getLogger(__name__)

# коды показателей (как в World Bank / внутренние RP.*)
GDP = "NY.GDP.MKTP.CD"
GDP_PC = "NY.GDP.PCAP.CD"
POP = "SP.POP.TOTL"
ARMY = "MS.MIL.TOTL.P1"
MILEX = "MS.MIL.XPND.CD"
DEBT_RATIO = "GC.DOD.TOTL.GD.ZS"
BUDGET = "RP.BUDGET"
DEBT = "RP.DEBT"
DEBT_PCT = "RP.DEBT_PCT"

METRIC_KEYS = {
    GDP: "gdp", GDP_PC: "gdp_pc", POP: "pop", ARMY: "army", MILEX: "milex",
    BUDGET: "budget", DEBT: "debt", DEBT_PCT: "debt_pct",
}
DYNAMIC_CODES = set(METRIC_KEYS)

# сколько процентов ВВП/населения/армии даёт одно событие за единицу масштаба (severity / 3)
EVENT_ECON = {
    "boom": (3.0, 0.2, 0.0), "tech": (1.2, 0.0, 0.1), "discovery": (1.5, 0.1, 0.0),
    "diplomacy": (0.7, 0.0, 0.0), "alliance": (0.5, 0.0, 0.3), "aid": (0.6, 0.3, 0.0),
    "harvest": (0.7, 0.1, 0.0), "holiday": (0.2, 0.0, 0.0), "sport": (0.3, 0.0, 0.0),
    "culture": (0.2, 0.0, 0.0), "space": (0.5, 0.0, 0.1), "election": (0.0, 0.0, 0.0),
    "market": (0.0, 0.0, 0.0), "protest": (-1.0, 0.0, -0.1), "strike": (-1.2, 0.0, 0.0),
    "cyber": (-0.7, 0.0, 0.0), "terror": (-1.0, -0.1, 0.0), "incident": (-0.8, 0.0, 0.2),
    "military": (-1.0, -0.1, 0.6), "war": (-2.0, -0.3, 0.8), "coup": (-2.5, -0.2, -0.5),
    "mutiny": (-3.0, -0.3, -0.8),
    "corruption": (-0.8, 0.0, 0.0), "trade_war": (-1.5, 0.0, 0.0), "disaster": (-1.2, -0.2, 0.0),
    "pandemic": (-1.8, -0.4, 0.0), "recession": (-2.5, -0.1, 0.0), "separatism": (-1.2, -0.2, 0.0),
    "blackout": (-0.8, 0.0, 0.0), "industrial": (-0.9, -0.1, 0.0), "refugees": (-0.6, -0.3, 0.0),
    "embassy": (-0.5, 0.0, 0.0), "energy": (-0.6, 0.0, 0.0), "leak": (-0.4, 0.0, 0.0),
    "crime": (-0.4, 0.0, 0.0), "history": (-1.5, -0.3, 0.0),
    "nuclear": (-5.0, -1.0, -1.5),          # ядерный удар: тяжёлый удар по экономике и армии
}

BASE_GROWTH = {"gdp": 0.018, "pop": 0.007, "army": 0.010}
CACHE_TTL = 180
_cache = {}
_lock = asyncio.Lock()


def invalidate():
    """Сбросить кэш после события/действия (вызывается из events/actions)."""
    _cache.clear()


def _clip(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def current_year() -> int:
    year = get_rp_datetime().get("year")
    return int(year) if year else datetime.now().year


def anchor_year() -> int:
    """Старт партии: с него копятся последствия решений, событий и войн (база данных — год РП)."""
    raw = db.get_setting("econ_start_year") or db.get_setting("rp_start_year")
    cur = current_year()
    try:
        base = int(raw) if raw else int(C.RP_START_YEAR or 0)
    except (TypeError, ValueError):
        base = 0
    if not base:
        anchor_date = db.get_setting("rp_anchor_date")
        try:                                             # сколько реальных дней идёт РП = столько лет
            days = (date.today() - date.fromisoformat(anchor_date)).days if anchor_date else 0
            base = cur - max(0, days)
        except (TypeError, ValueError):
            base = cur
    base = max(1917, base)
    return min(base, cur) if cur else base


def _event_step(kind: str, severity: int):
    """Во сколько раз одно событие меняет ВВП/население/армию (ограничено, чтобы не было абсурда)."""
    gdp, pop, army = EVENT_ECON.get(kind, (0.0, 0.0, 0.0))
    k = _clip(severity, 1, 5) / 3.0
    return (_clip(1 + gdp / 100.0 * k, 0.80, 1.20),
            _clip(1 + pop / 100.0 * k, 0.85, 1.15),
            _clip(1 + army / 100.0 * k, 0.85, 1.20))


_ECON_RE = re.compile(
    r"эконом|инвест|торгов|завод|фабрик|порт|дорог|налог|бюджет|реформ|строй|"
    r"экспорт|импорт|рын|банк|технолог|производ|шахт|нефт|газ|сельск|урожай", re.I)


async def _base_map(code: str, year: int):
    """{ISO: значение World Bank} на базовый год. До 1960 — историческая база."""
    if year < 1960:
        import historybase
        values = historybase.values(code, year)
        for aggregate, iso in (("YUG", "SRB"), ("CSK", "CZE")):
            if aggregate in values and year >= 1918:
                values[iso] = values.pop(aggregate)
        return values
    from worldbank import fetch_top
    rows, _used = await fetch_top(code, year, 400)
    out = {}
    for r in rows:
        iso = r.get("countryiso3code")
        value = r.get("value")
        if iso and value is not None:
            out[iso] = float(value)
    return out


def _fill_missing(year: int, maps) -> int:
    """World Bank отдаёт не всё: у России нет «численности армии» раньше 1992 года, у части стран — долга.
    Дозаполняем пропуски по исторической базе (только по странам, которые в этом году вообще известны),
    чтобы показатель не пропадал и в приложении вместо силы не оставался «ноль»."""
    if year < 1960:
        return 0
    known = set()
    for _code, mp in maps:
        known |= set(mp)
    if not known:
        return 0
    import historybase
    filled = 0
    for code, mp in maps:
        missing = known - set(mp)
        if not missing:
            continue
        try:
            source = historybase.values(code, year)
        except Exception:
            log.debug("historybase не дал %s за %s", code, year, exc_info=True)
            continue
        for iso in missing:
            value = source.get(iso)
            if value:
                mp[iso] = float(value)
                filled += 1
    return filled


def _rp_history(anchor: int, upto: int, is_current: bool) -> dict:
    """События/действия/потери/стабильность для расчёта. Выполняется в потоке БД."""
    events = db.execute("SELECT country, kind, severity, rp_year FROM world_events")
    acts = db.execute("SELECT country, text, summary FROM player_actions")
    actions = {}
    for a in acts:
        iso = to_iso(a.get("country"))
        if not iso:
            continue
        rec = actions.setdefault(iso, {"count": 0, "econ": 0})
        rec["count"] += 1
        if _ECON_RE.search(((a.get("text") or "") + " " + (a.get("summary") or ""))):
            rec["econ"] += 1
    states = {to_iso(r["country"]): r for r in db.all_states()} if is_current else {}
    losses = world._load("war_losses", {}) if is_current else {}
    return {"events": events, "actions": actions, "states": states, "losses": losses}


async def _build_snapshot(year: int) -> dict:
    """Считает экономику всех стран на год. Кэшируется выше.

    База — фактические данные САМОГО года РП (World Bank с 1960, историческая оценка до 1960),
    а события, решения игроков, войны и стабильность накладываются множителями поверх неё.
    Раньше база жёстко бралась на год старта партии (1936) и не росла: в 1990-м ВВП США
    оставался ~110 млрд вместо реальных ~6 трлн."""
    current = current_year()
    anchor = anchor_year()
    from worldbank import MAX_YEAR as WB_MAX_YEAR
    base_year = min(year, WB_MAX_YEAR)                    # фактические данные на год РП
    forecast = year > WB_MAX_YEAR
    is_current = year >= current
    real_year = base_year if base_year >= 1960 else 0     # год фактических данных World Bank

    async def base(code):
        try:
            return await _base_map(code, base_year)
        except Exception:
            log.exception("World Bank не отдал %s за %s", code, base_year)
            return {}

    gdp0_map, pop0_map, army0_map, milex0_map, dr0_map = await asyncio.gather(
        base(GDP), base(POP), base(ARMY), base(MILEX), base(DEBT_RATIO)
    )
    if not gdp0_map and base_year != anchor:
        # Сети/данных за год РП нет — считаем от года старта партии, лишь бы таблицы не опустели.
        log.warning("Данных World Bank за %s нет — РП-экономика считается от %s года", base_year, anchor)
        base_year = min(anchor, WB_MAX_YEAR)
        real_year = base_year if base_year >= 1960 else 0
        forecast = year > WB_MAX_YEAR
        gdp0_map, pop0_map, army0_map, milex0_map, dr0_map = await asyncio.gather(
            base(GDP), base(POP), base(ARMY), base(MILEX), base(DEBT_RATIO)
        )
    union_members=set()
    if base_year in (1990,1991) and int(db.get_setting("rp_start_year") or year)<=1990 and not world._load("campaign_state",{}).get("sovietTransition"):
        import historical_maps,agreements
        titles=agreements.owners()
        union_members={k for k in historical_maps.USSR.split() if k not in titles.values()
                       and any(pid.startswith(k+"-") and v=="RUS" for pid,v in titles.items())}
        # WDI Russia excludes the other republics. Sum only reported values.
        for series in (gdp0_map,pop0_map):
            if "RUS" in series:
                series["RUS"]+=sum(series.get(k,0) for k in sorted(union_members))
    try:                                                   # пропуски World Bank (армия РФ до 1992 и т.п.)
        _fill_missing(base_year, ((GDP, gdp0_map), (POP, pop0_map), (ARMY, army0_map),
                                  (MILEX, milex0_map), (DEBT_RATIO, dr0_map)))
    except Exception:
        log.exception("Не удалось дозаполнить пропуски World Bank за %s", base_year)
    # Последствия решений партии копятся со старта партии (anchor), а не с года данных.
    hist = await db.arun(_rp_history, anchor, year, is_current)

    try:                                                   # анкеты — запасной источник базы
        from ranking import profile_values
        prof = profile_values()
    except Exception:
        prof = {}
    spending_map = {}
    try:                                                   # доли ВВП на медицину/образование/транспорт из анкет
        for _iso, _rec in (world._load("profiles", {}) or {}).items():
            if isinstance(_rec, dict) and _rec.get("kind") == "country":
                _f = _rec.get("f") or {}
                spending_map[to_iso(_iso)] = {k: society.spending_from_fields(_f, k) for k in society.SPENDING}
    except Exception:
        log.exception("Не удалось прочитать расходы ВВП из анкет")
    ann = world.annexed_map() if is_current else {}
    annexed_owners = {}
    for loser, winner in (ann or {}).items():
        if not loser or not winner or loser == winner:
            continue
        annexed_owners.setdefault(winner, []).append(loser)
        # присоединённые территории входят в базу победителя
        gdp_loser = float(gdp0_map.get(loser) or 0)
        for mp in (gdp0_map, pop0_map, army0_map, milex0_map):
            if loser in mp:
                mp[winner] = float(mp.get(winner) or 0) + float(mp.pop(loser) or 0)
        if loser in dr0_map:
            dr_loser = float(dr0_map.pop(loser) or 0)
            gdp_winner = float(gdp0_map.get(winner) or 0)
            gdp_before = max(0.0, gdp_winner - gdp_loser)
            if dr_loser and gdp_loser and gdp_winner:
                dr0_map[winner] = round((float(dr0_map.get(winner) or 0) * gdp_before +
                                         dr_loser * gdp_loser) / max(1.0, gdp_winner), 2)
        lp = prof.pop(loser, None)
        if lp:
            wp = prof.setdefault(winner, {})
            for k in ("gdp", "pop", "army"):
                if lp.get(k):
                    wp[k] = float(wp.get(k) or 0) + float(lp[k])
    try:
        res_state = resources.load()
    except Exception:
        log.exception("Не удалось загрузить ресурсы мира")
        res_state = {}
    try:
        soc_state = society.load()
    except Exception:
        log.exception("Не удалось загрузить законы/мобилизацию")
        soc_state = {}
    war_army = {}
    if is_current:
        try:
            from ranking import war_forces
            war_army = {to_iso(k): v for k, v in (await db.arun(war_forces)).items()}
        except Exception:
            log.exception("Не удалось прочитать силы из войн")

    events_by = {}
    for e in hist["events"]:
        iso = to_iso(e.get("country"))
        if not iso:
            continue
        ev_year = e.get("rp_year")
        if ev_year is None:
            if not is_current:
                continue
            ev_year = year
        try:
            ev_year = int(ev_year)
        except (TypeError, ValueError):
            continue
        if anchor <= ev_year <= year:
            events_by.setdefault(iso, []).append((ev_year, e.get("kind") or "", int(e.get("severity") or 1)))

    wars = world.wars() if is_current else []
    war_count = {}
    for a, b in wars:
        war_count[a] = war_count.get(a, 0) + 1
        war_count[b] = war_count.get(b, 0) + 1
    tension = world.tension() if is_current else {}

    countries = {}
    all_isos = set(gdp0_map) | set(pop0_map) | set(army0_map) | set(prof) | set(war_army)
    # исторические акторы (H_THIRD_REICH, H_USSR, H_KINGDOM_ITALY…) — не страны экономики:
    # их анкеты/данные сводятся к ISO (DEU, RUS, ITA) в ranking.profile_values, а сами коды в таблицы не идут
    all_isos = {i for i in all_isos if not str(i).upper().startswith("H_")}
    established = set(prof) | set(war_army) | world.player_isos() | set(annexed_owners)
    established.update(i for pair in wars for i in pair)
    for iso in sorted(all_isos):
        if iso in ann or iso in union_members:
            continue
        if iso not in established and not country_exists(iso, base_year):
            continue
        try:
            p = prof.get(iso) or {}
            gdp0 = gdp0_map.get(iso) or p.get("gdp")
            pop0 = pop0_map.get(iso) or p.get("pop")
            army0 = army0_map.get(iso) or p.get("army")
            milex0 = milex0_map.get(iso)
            debt_ratio = _clip(float(dr0_map.get(iso) or 0.0), 0.0, 300.0)
            if not (gdp0 or pop0 or army0):
                continue
            row = _country_row(
                iso, year, base_year, is_current, gdp0, pop0, army0, milex0, debt_ratio,
                events_by.get(iso, []), hist["actions"].get(iso), hist["losses"].get(iso),
                hist["states"].get(iso), war_count.get(iso, 0), war_army.get(iso),
                tension.get(iso, 0.0), res_state, soc_state, spending_map.get(iso),
                real_year=real_year, anchor=anchor,
            )
            row["annexed"] = sorted(annexed_owners.get(iso, []))
            row["unionEstimate"]=bool(iso=="RUS" and union_members)
            row["forecast"] = forecast
            row["historical"] = base_year < 1960
            countries[iso] = row
        except Exception:
            log.exception("Экономика страны %s не посчиталась", iso)
    return {"year": year, "anchor": anchor, "base_year": base_year, "real_year": real_year, "forecast": forecast,
            "historical": base_year < 1960, "current": is_current, "countries": countries}


def _country_row(iso, year, base_year, is_current, gdp0, pop0, army0, milex0, debt_ratio,
                 events, act, loss, state, war_count, war_force, tension, res_state=None, soc_state=None,
                 spending=None, real=None, real_year=0, anchor=None) -> dict:
    gdp0, pop0, army0 = float(gdp0 or 0), float(pop0 or 0), float(army0 or 0)
    real = real or {}
    rg, rp, ra, rm = real.get("gdp"), real.get("pop"), real.get("army"), real.get("milex")
    real_year = int(real_year or 0)
    extra_years = max(0, year - real_year) if real_year else 0     # прогноз после MAX_YEAR — от факта последнего года
    years = max(0, year - base_year)
    start = int(anchor or base_year)                       # старт партии: с него копятся последствия решений
    span = max(0, year - start)
    ev_years, event_g, event_p, event_a = {}, 1.0, 1.0, 1.0
    for ey, kind, sev in events:
        gm, pm, am = _event_step(kind, sev)
        f = ev_years.setdefault(ey, [1.0, 1.0, 1.0])
        f[0], f[1], f[2] = f[0] * gm, f[1] * pm, f[2] * am
        event_g, event_p, event_a = event_g * gm, event_p * pm, event_a * am

    action_g = action_a = 1.0
    acts = act or {}
    if is_current and acts:
        action_g = _clip(1 + 0.0012 * acts.get("count", 0) + 0.0020 * acts.get("econ", 0), 1.0, 1.30)
        action_a = _clip(1 + 0.0007 * acts.get("count", 0), 1.0, 1.20)

    deaths = 0.0
    if is_current and loss:
        deaths = float(loss.get("killed", 0) or 0) + 0.15 * float(loss.get("wounded", 0) or 0)
    war_g = 1.0
    if is_current and war_count:
        war_g = _clip(1 - 0.04 * war_count - (deaths / (pop0 or rp) * 3 if (pop0 or rp) else 0), 0.65, 1.0)
    stability = float((state or {}).get("stability", 60))
    state_g = 1 + ((stability - 60) / 100) * 0.15 if is_current else 1.0
    tension = float(tension or 0)
    tension_g = 1 - _clip(tension / 100 * 0.12, 0, 0.12) if is_current else 1.0
    cur_g = action_g * war_g * state_g * tension_g
    if is_current and isinstance(soc_state, dict):
        _soc = soc_state.get(iso) or {}
        _ic = _soc.get("ideology_change") if isinstance(_soc, dict) else None
        if isinstance(_ic, dict):
            _un = max(0.0, min(100.0, float(_ic.get("unrest") or 0)))
            cur_g *= max(0.65, 1.0 - _un / 100.0 * 0.35)      # волнения после смены идеологии бьют по экономике
    spend = spending or {}
    sp_health = _clip(float(spend.get("healthcare", 5.0)), 0.0, 30.0)
    sp_edu = _clip(float(spend.get("education", 4.0)), 0.0, 30.0)
    sp_trans = _clip(float(spend.get("transport", 3.0)), 0.0, 30.0)
    social_rate = _clip(0.07 + (sp_health + sp_edu + sp_trans) / 100.0, 0.07, 0.45) if is_current else 0.19
    if is_current:                                           # вложения в людей и инфраструктуру дают небольшой импульс росту
        social_g = _clip(1.0 + (sp_health - 5.0) * 0.0015 + (sp_edu - 4.0) * 0.002 + (sp_trans - 3.0) * 0.001,
                         0.95, 1.07)
        cur_g *= social_g

    def natural(value, base, rate):
        """Явно переданный ряд (факт года) растёт темпом rate, иначе берётся готовая база года."""
        if value:
            return float(value) * (1 + rate) ** extra_years
        return base or 0.0

    def path(base, step):
        """Путь без решений партии: факт года РП, а после последнего года данных — рост по темпу."""
        v = float(base or 0)
        if v and years:
            v *= (1 + BASE_GROWTH[("gdp", "pop", "army")[step]]) ** years
        return v

    def cum_events(step: int, upto: int = None) -> float:
        cum = 1.0
        for y in range(start, (year if upto is None else int(upto)) + 1):
            cum *= ev_years.get(y, [1.0, 1.0, 1.0])[step]
        caps = (0.25, 4.0) if step == 0 else ((0.5, 2.5) if step == 1 else (0.25, 5.0))
        return _clip(cum, *caps)

    def final_growth(base: float, rate: float, step: int, value=None) -> float:
        nat = natural(value, base, rate) if value else path(base, step)
        return nat * cum_events(step) if nat else 0.0

    gdp_nat = natural(rg, gdp0, BASE_GROWTH["gdp"]) if rg else path(gdp0, 0)
    res_bonus = resources.gdp_bonus(iso, res_state, gdp_nat or gdp0) if res_state else 0.0
    if not (gdp0 or rg):
        res_bonus = 0.0
    has_gdp = bool(gdp0 or rg or res_bonus)
    soc = (soc_state or {}).get(iso, {}) if soc_state else {}
    mob = float(soc.get("mobilization") or 0) if is_current else 0.0
    mig = float(soc.get("migration") or 0) if is_current else 0.0
    pol = (soc.get("policies") or {}) if is_current else {}
    gdp_final = final_growth(gdp0, BASE_GROWTH["gdp"], 0, rg) * cur_g + res_bonus
    gdp_final *= 1 - min(0.25, mob * 1.5 + mig * 1.5)
    gdp_final *= {"mixed": 0.995, "war": 0.98, "total": 0.95}.get(pol.get("economy"), 1.0)
    has_pop = bool(pop0 or rp)
    pop_final = max(1.0, final_growth(pop0, BASE_GROWTH["pop"], 1, rp) - deaths) if has_pop else 0.0
    if mig and pop_final:
        pop_final = max(1.0, pop_final * (1 - min(0.5, mig)))
    has_army = bool(army0 or ra or war_force)
    army_final = final_growth(army0, BASE_GROWTH["army"], 2, ra) * (action_a if (army0 or ra) else 1.0)
    if is_current and war_force:
        army_final = float(war_force)
    if is_current and mob and pop_final:
        army_final += pop_final * mob          # мобилизация добавляет людей в строй
    army_final *= {"limited": 1.02, "universal": 1.05}.get(pol.get("conscription"), 1.0)

    # Ограничиваем совокупное влияние повторяющихся бонусов относительно факта года (за годы партии).
    def bounded_gdp(value, elapsed):
        if not gdp_nat or not math.isfinite(value):
            return value
        return _clip(value, 0.0, gdp_nat * 1.10 ** max(1, elapsed))

    gdp_final = bounded_gdp(gdp_final, span)
    ref_gdp = gdp_nat if gdp_nat > 0 else (gdp0 if gdp0 > 0 else max(res_bonus, 0.0))
    debt = ref_gdp * (_clip(debt_ratio, 0.0, 300.0) if debt_ratio > 0 else 35.0) / 100.0 if ref_gdp else 0.0
    revenue = expenses = interest = military = budget = 0.0
    if has_gdp and gdp_final:
        tax, other_rate = 0.26, 0.03
        if rm and rg:
            milex_ratio = float(rm) / float(rg)
        elif milex0 and gdp0:
            milex_ratio = milex0 / gdp0
        else:
            milex_ratio = 0.025
        milex_ratio = _clip(milex_ratio, 0.002, 0.15)

        def _year_budget(gdp_y: float, debt_now: float):
            """Доходы/расходы/интерес и сальдо за год. Ставка ограничена, иначе долг за
            десятки лет РП уходит в бесконечность и ломает таблицы (inf − inf → NaN)."""
            rev = gdp_y * tax
            soc_w = gdp_y * social_rate
            oth = gdp_y * other_rate
            mil = gdp_y * milex_ratio * (1 + 0.15 * (war_count or 0)) * (1 + mob * 1.5)
            rt = min(0.12, 0.035 + max(0.0, debt_now / max(gdp_y, 1) - 0.5) * 0.02 + tension / 100 * 0.01)
            itr = debt_now * rt
            exp = soc_w + oth + mil + itr
            return rev, exp, itr, mil, rev - exp

        if rg:                                   # факт World Bank на год РП: бюджет за сам год
            revenue, expenses, interest, military, budget = _year_budget(gdp_final, debt)
            debt = min(max(0.0, debt - budget), max(gdp_nat, 1.0) * 3.0)
        elif not years:
            revenue, expenses, interest, military, budget = _year_budget(gdp_final, debt)
        else:
            cum_gdp = 1.0
            for y in range(start, base_year + 1):             # что партия уже нажила к году последних данных
                cum_gdp *= ev_years.get(y, [1.0, 1.0, 1.0])[0]
            for y in range(base_year + 1, year + 1):
                cum_gdp *= ev_years.get(y, [1.0, 1.0, 1.0])[0]
                nat_y = gdp0 * (1 + BASE_GROWTH["gdp"]) ** (y - base_year)
                gdp_y = nat_y * _clip(cum_gdp, 0.25, 4.0) * cur_g + res_bonus
                gdp_y = gdp_final if y == year else bounded_gdp(gdp_y, y - base_year)
                revenue, expenses, interest, military, budget = _year_budget(gdp_y, debt)
                debt = min(max(0.0, debt - budget), max(gdp_y, 1.0) * 3.0)   # долг ≤ 300% ВВП года
    if iso=="RUS" and is_current and year in (1990,1991) and has_gdp:
        import transition
        rp=get_rp_datetime()
        start=int(db.get_setting("rp_start_year") or year)
        stage=transition.crisis(datetime(year,rp.get("month") or 1,rp.get("day") or 1),world._load("campaign_state",{}),start)
        if stage:
            # One additional percentage point of annual GDP each month.
            gap=max(0,budget+gdp_final*stage*.01)
            expenses+=gap
            budget-=gap
            debt=min(debt+gap,gdp_final*3)
    milex_final = military
    gdp_pc = gdp_final / pop_final if gdp_final and pop_final else 0.0
    growth_ref = gdp_nat if gdp_nat > 0 else gdp0
    row = {
        "gdp": gdp_final if has_gdp else None, "gdp_base": gdp0 or rg or None,
        "gdp_natural": gdp_nat or None, "real_year": real_year,
        "gdp_pc": gdp_pc if gdp_pc else None, "pop": pop_final if has_pop else None,
        "army": army_final if has_army else None, "milex": milex_final,
        "budget": budget if has_gdp else None, "revenue": revenue, "expenses": expenses,
        "debt": debt if ref_gdp else None, "interest": interest, "military": military,
        "budget_pct": (budget / gdp_final * 100) if gdp_final else 0.0,
        "debt_pct": (debt / gdp_final * 100) if ref_gdp and gdp_final else None,
        "growth": ((gdp_final / growth_ref - 1) * 100) if growth_ref else 0.0,
        "resource_bonus": res_bonus, "mobilization": mob, "migration": mig,
        "mobilized": (pop_final * mob) if mob else 0.0,
        "event_mult": _clip(event_g, 0.25, 4.0), "action_mult": action_g, "war_mult": war_g,
        "war_count": war_count or 0, "stability": stability, "tension": tension,
        "spending": {"healthcare": sp_health, "education": sp_edu, "transport": sp_trans},
        "social_rate": social_rate,
        "base_year": base_year, "year": year, "source": "rp",
    }
    # Страховка: NaN/inf из входных данных не должны уходить в таблицы и шкалы (round(NaN) → ValueError).
    for k, v in list(row.items()):
        if isinstance(v, float) and not math.isfinite(v):
            log.warning("Экономика %s/%s: нечисловое значение %r — сброшено", iso, k, v)
            row[k] = None if k in ("gdp", "gdp_base", "gdp_natural", "gdp_pc", "pop", "army", "milex",
                                   "budget", "debt") else 0.0
    return row


def data_base_year() -> int:
    """Год фактических данных, от которого считает РП-модель: сам год РП (не позже MAX_YEAR)."""
    from worldbank import MAX_YEAR
    return min(current_year(), MAX_YEAR)


def cached_country(iso: str, year: int = None):
    """Данные страны из уже собранного снимка экономики, иначе None (без сети)."""
    y = int(year or current_year())
    hit = _cache.get(y)
    return hit[1]["countries"].get(iso) if hit else None


async def snapshot(year: int) -> dict:
    year = int(year)
    hit = _cache.get(year)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    async with _lock:
        hit = _cache.get(year)
        if hit and time.time() - hit[0] < CACHE_TTL:
            return hit[1]
        data = await _build_snapshot(year)
        _cache[year] = (time.time(), data)
        for old in sorted(_cache)[:-12]:
            _cache.pop(old, None)
        return data


async def build_top(code: str, year: int, count: int):
    """(строки, год) для РП-топа. Строки: iso/name/value/src='rp'."""
    snap = await snapshot(year)
    key = METRIC_KEYS.get(code)
    if not key:
        return [], year
    rows = []
    for iso, d in snap["countries"].items():
        value = d.get(key)
        if value is None:
            continue
        try:
            value = float(value)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(value):                    # NaN/inf не попадают в таблицу
            continue
        if code != BUDGET and value <= 0 and not (code in (DEBT, DEBT_PCT) and value == 0):
            continue
        rows.append({"iso": iso, "name": campaign_name(iso, year), "value": value, "src": "rp"})
    rows.sort(key=lambda r: r["value"], reverse=True)
    return rows[:count], year


async def panel(iso: str, year: int = None):
    """(HTML-текст панели страны, данные для кнопок)."""
    year = int(year or current_year())
    snap = await snapshot(year)
    if iso not in snap["countries"]:
        iso = to_iso(iso)
    data = snap["countries"].get(iso)
    from worldbank import ISO_RU, format_value as fmt
    name = campaign_name(iso, year)
    if not data:
        return (f"🏛 <b>ЭКОНОМИКА · {esc(name)}</b>\n\n"
                "📭 Нет данных World Bank: страна новая, либо база за этот год недоступна.\n"
                "<i>Для новых стран базу можно задать анкетой (/anketa) или через /economy start.</i>",
                {"year": year, "anchor": snap["anchor"], "iso": iso, "empty": True})

    cnt = snap["countries"]

    def rank(key: str, signed: bool = False):
        vals = [(i, r.get(key)) for i, r in cnt.items()
                if r.get(key) is not None and (signed or (r.get(key) or 0) > 0)]
        vals.sort(key=lambda kv: kv[1], reverse=True)
        pos = next((n for n, (i, _v) in enumerate(vals, 1) if i == iso), None)
        return pos, len(vals)

    gdp_pos, gdp_total = rank("gdp")
    pop_pos, pop_total = rank("pop")
    army_pos, army_total = rank("army")
    debt_pos, debt_total = rank("debt", signed=True)
    budget_pos, budget_total = rank("budget", signed=True)

    def place(pos, total):
        return f"#{pos} из {total}" if pos else "—"

    gdp = data.get("gdp")
    pop = data.get("pop")
    army = data.get("army")
    debt = data.get("debt")
    budget = data.get("budget")
    debt_pct = data.get("debt_pct")
    ryear = data.get("real_year") or 0
    if data.get("historical"):
        base_txt = "историческая база-оценка до 1960"
    elif ryear:
        base_txt = f"база World Bank {ryear} + РП-эффекты"
    else:
        base_txt = "база World Bank + РП-события"
    if data.get("unionEstimate"):
        base_txt += " · СССР, сумма доступных данных республик, оценка"
    span_txt = (f"{data['base_year']} → {year}" if int(data["base_year"]) != int(year)
                else f"{year} год")
    lines = [f"🏛 <b>ЭКОНОМИКА · {esc(name)}</b>",
             f"<i>{span_txt} · {base_txt}"
             + (" · прогноз после 2026" if data.get("forecast") else "") + "</i>",
             "━━━━━━━━━━━━━━━━"]
    if data.get("annexed"):
        lines.append("🏴 <b>В составе:</b> " + esc(", ".join(ISO_RU.get(x, x) for x in data["annexed"])))
    if gdp:
        lines.append(f"💰 <b>ВВП:</b> {fmt(gdp, 'usd')} · 🥇 <b>{place(gdp_pos, gdp_total)}</b>")
        if ryear and not data.get("historical"):
            lines.append(f"   РП-эффект (события, войны, решения): <b>{data.get('growth', 0):+.1f}%</b> "
                         f"к базовой траектории")
        else:
            lines.append(f"   РП-эффект к базе {data['base_year']}: "
                         f"<b>{data.get('growth', 0):+.1f}%</b>")
    if pop:
        lines.append(f"👥 <b>Население:</b> {fmt(pop, 'people')} · <b>{place(pop_pos, pop_total)}</b>")
    if army:
        lines.append(f"🪖 <b>Армия:</b> {fmt(army, 'people')} · <b>{place(army_pos, army_total)}</b>")
    if budget is not None:
        lines += ["",
                  f"🏦 <b>Сальдо бюджета {year}:</b> {fmt(budget, 'usd_signed')} "
                  f"({data.get('budget_pct', 0):+.1f}% ВВП) · <b>{place(budget_pos, budget_total)}</b>",
                  f"   доходы {fmt(data.get('revenue', 0), 'usd')} · "
                  f"расходы {fmt(data.get('expenses', 0), 'usd')}",
                  f"   из них армия {fmt(data.get('military', 0), 'usd')} · "
                  f"обслуживание долга {fmt(data.get('interest', 0), 'usd')}"]
    if debt is not None:
        lines += [f"🧾 <b>Госдолг:</b> {fmt(debt, 'usd')} · "
                  f"{debt_pct:.1f}% ВВП · <b>{place(debt_pos, debt_total)}</b>"]
    if snap["current"]:
        lines += ["", f"🌡 Напряжённость: {data.get('tension', 0):.0f}/100 · "
                       f"стабильность: {data.get('stability', 60):.0f}/100"]
        if data.get("mobilization") or data.get("migration"):
            lines.append(f"🪖 Мобилизация: <b>{data.get('mobilization', 0) * 100:.0f}%</b> · "
                         f"миграция: <b>{data.get('migration', 0) * 100:.1f}%</b>")
    res_b = float(data.get("resource_bonus") or 0)
    if abs(res_b) >= 1:
        lines.append(f"⛏ Вклад ресурсов в ВВП: <b>{fmt(res_b, 'usd_signed')}</b>")
    lines += [f"📊 РП-факторы: события ×{data.get('event_mult', 1):.2f}, "
              f"действия ×{data.get('action_mult', 1):.2f}"
              + (f", войны ×{data.get('war_mult', 1):.2f}" if data.get("war_count") else ""),
              "⛏ Ресурсы, доли и фиксация цен: <code>/resource</code>", ""]
    if budget is not None and budget < 0:
        lines.append("⚠️ <b>Дефицит:</b> госдолг растёт. Профицит появится при росте доходов или сокращении расходов.")
    elif budget is not None:
        lines.append("✅ <b>Профицит:</b> госдолг снижается.")
    lines.append("<i>Стартовая база эпохи, затем развитие партии с учётом событий, решений и войн.</i>")
    return "\n".join(lines), {"year": year, "anchor": snap["anchor"], "iso": iso,
                              "empty": False, "gdp": gdp, "budget": budget, "debt": debt}


def status_text() -> str:
    cur, base = current_year(), data_base_year()
    start = anchor_year()
    kind = "историческая оценка" if base < 1960 else "World Bank"
    return (f"🏛 <b>РП-ЭКОНОМИКА</b>\n\n"
            f"Сейчас в РП: <b>{cur}</b>\n"
            f"Данные: <b>{base}</b> г. ({kind})\n"
            f"Партия началась в <b>{start}</b> г. — с тех пор показатели меняют события, решения и войны.\n\n"
            "База — фактические данные года РП (до 1960 — историческая оценка, с 1960 — World Bank), "
            "поверх неё множителями ложатся решения партии.\n\n"
            "Сменить старт партии: <code>/economy start 1917</code> (админ).")



