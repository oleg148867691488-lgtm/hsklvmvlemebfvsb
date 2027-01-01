"""Telegram front orders and reports for the shared map campaign."""
import json
import time
from datetime import datetime
from functools import lru_cache

import agreements
import config as C
import database as db
import mapnews
import miniapp_api as api
import world
from histcountries import country_records, to_iso
from textutils import esc
from worldbank import ISO_RU

KEY = "map_orders"
MODES = {"attack": "наступление", "defend": "оборона", "stop": "остановка", "split": "разделение армии", "move": "переброска"}


def pair(w):
    return to_iso(w["a"]), to_iso(w["b"])


def enabled(w):
    a, b = pair(w)
    players = api.players_map()
    if not (a in players or b in players):
        return False
    lands = set(agreements.owners().values())
    return a in lands and b in lands


def pending():
    return json.loads(db.get_setting(KEY) or "{}")


@lru_cache(maxsize=1)
def geometry():
    import gzip
    from pathlib import Path
    with gzip.open(Path(__file__).with_name("simulation_map.json.gz"), "rt", encoding="utf8") as f:
        return json.load(f)["provinces"]


@lru_cache(maxsize=1)
def _land_edges():
    areas = geometry()
    return {p["id"]: [areas[j]["id"] for j in p["neighbors"]] for p in areas}


def has_border(me, foe):
    import simulation
    ctrl = agreements.owners()
    ctrl.update((simulation.clock() or {}).get("control", {}))
    blocked = agreements.read()["dmz"]
    edges = _land_edges()
    return any(ctrl.get(adj) == foe and not blocked.get(adj)
               for pid, owner in ctrl.items() if owner == me and not blocked.get(pid)
               for adj in edges.get(pid, ()))


def validate_move(spec, me, foe, units):
    import moveorders
    import simulation
    ctrl = agreements.owners()
    ctrl.update((simulation.clock() or {}).get("control", {}))
    def resolve(action, clause, field):
        mode = spec[action]
        target = moveorders.destination(spec.pop(clause), ctrl, me, foe)
        if not target:
            if mode == "move":
                raise ValueError("Куда направить войска? Укажи название или код области.")
            return ""
        if mode in ("stop", "split") or ctrl.get(target) not in (me,foe) or agreements.read()["dmz"].get(target):
            raise ValueError("Эта цель недоступна для выбранного приказа.")
        if mode == "move" and ctrl[target] == foe:
            mode = spec[action] = "attack"
        if (mode == "attack") != (ctrl[target] == foe):
            raise ValueError("Для атаки выбери область противника, для обороны — свою.")
        spec[field] = target
        city = next((p["cityName"] for p in geometry() if p["id"] == target), "")
        return (city or agreements.area_names()[target]) + " (" + target + ")"

    target = resolve("mode", "clause", "target")
    second = resolve("rest", "restClause", "restTarget") if spec.get("rest") else ""
    mode = spec["mode"]
    roster = country_records(api._ctry_all()).get(me, {}).get("army", {}).get("armies", {})
    size = len(units) if units is not None else None
    wanted = spec.pop("armyName", None)
    if wanted:
        matches = [(aid,ar) for aid,ar in roster.items() if ar.get("name","").casefold() == wanted.casefold()]
        if len(matches) != 1:
            raise ValueError(f"Не нашёл «{wanted}». Проверь название в разделе «Генералы».")
        aid, ar = matches[0]
        size = len(ar["divs"])
        spec["armyId"] = aid
    elif mode == "split" and len([ar for ar in roster.values() if ar.get("divs")])>1:
        raise ValueError("Укажи название одной армии для разделения.")
    if len(roster) >= 60 and any(key in spec for key in ("count","divisor","percent")):
        raise ValueError("Достигнут предел в 60 армий. Выбери целую армию.")
    count = spec.get("count")
    portion = ""
    if spec.get("divisor"):
        portion = "1/" + str(spec["divisor"])
        if size is not None:
            count = max(1, size // spec["divisor"])
    if spec.get("percent"):
        portion = str(spec["percent"]) + "%"
        if size is not None:
            count = max(1, size * spec["percent"] // 100)
    if size is not None and (not size or count and (count>size or count==size and (mode=="split" or spec.get("rest")))):
        raise ValueError(f"В распоряжении {size} дивизий. Проверь число и оставь часть войск для второй группы.")
    parts = [wanted or "Все армии", MODES[mode]]
    if count or portion:
        parts[0] = (wanted + " · " if wanted else "") + (f"{count} див." if count else portion + " сил")
    if target:
        parts.append(target)
    if spec.get("rest"):
        parts.append("остальные — " + MODES[spec["rest"]])
        if second:
            parts.append(second)
    return " · ".join(parts)


def order(uid, wid, mode, move=None):
    if move is None and mode not in ("attack","defend","stop"):
        raise ValueError("Неизвестный приказ.")
    with api._save_lock, db.tx():
        w = db.war_get(wid)
        me = api._player_iso(uid)
        if not w or mode not in MODES or me not in pair(w) or not enabled(w):
            raise ValueError("Управлять фронтом может только игрок одной из сторон.")
        if api.players_map().get(me) != uid:
            raise ValueError("Проверь, кто командует страной через /mycountry.")
        foe = next(k for k in pair(w) if k != me)
        if not any(set(p) == {me, foe} for p in world.wars()):
            raise ValueError("Война завершена.")
        import campaign
        if any(k in campaign.frozen_states(campaign.read()) for k in (me,foe)):
            raise ValueError("Капитуляция уже состоялась. Откройте мирную конференцию в /app.")
        units = country_records(api._army_all()).get(me, {}).get("units")
        spec = dict(move or {"mode":mode})
        detail = validate_move(spec,me,foe,units) if move else MODES[mode]
        front = spec["mode"]=="attack" or (spec["mode"]=="defend" and not spec.get("target"))
        second_front = spec.get("rest")=="attack" or (spec.get("rest")=="defend" and not spec.get("restTarget"))
        if (front or second_front) and not has_border(me, foe):
            raise ValueError("Нет общей сухопутной линии фронта вне ДМЗ. Для высадки открой /app.")
        if units == [] and mode != "stop":
            raise ValueError("На карте нет дивизий. Сначала подготовь войска.")
        orders = pending()
        previous = orders.get(me)
        replaced = bool(previous)
        queued = dict(uid=uid, foe=foe, ts=time.time(), **spec)
        # Separate armies in the same war can receive independent moves before a tick.
        if (previous and previous.get("armyId") and spec.get("armyId")
                and previous["uid"] == uid and previous["foe"] == foe):
            other = previous.pop("otherArmies", [])
            other.append(previous)
            queued["otherArmies"] = [o for o in other if o["armyId"] != spec["armyId"]]
            replaced = len(queued["otherArmies"]) != len(other)
        orders[me] = queued
        db.set_setting(KEY, json.dumps(orders))
        return (f"Приказ принят — {detail}. Исполнение в следующий игровой день."
                + (" Предыдущий приказ в очереди заменён." if replaced else ""))


def describe(w):
    import simulation
    a, b = pair(w)
    with api._save_lock:
        clock = simulation.clock() or {}
        owners = agreements.owners()
        armies = country_records(api._army_all())
        players = api.players_map()
        names = agreements.area_names()
        parts, forces = [], []
        for side, enemy in ((a,b), (b,a)):
            held = [names.get(pid, pid) for pid, controller in clock.get("control", {}).items()
                    if controller == side and owners.get(pid) == enemy]
            name = ISO_RU.get(side, side)
            if held:
                areas = ", ".join(sorted(held)[:8])
                extra = f" и ещё {len(held)-8}" if len(held) > 8 else ""
                parts.append(f"{name} удерживает областей противника — {len(held)}. {areas}{extra}.")
            rec = (armies if side in players else clock.get("npc", {})).get(side)
            if rec is not None:
                forces.append(f"{name} — {len(rec.get('units', []))} див.")
        fights = sum({x["atkOwner"], x["defOwner"]} == {a,b} for x in clock.get("battles", []))
        if not parts:
            parts.append("Ни одна сторона не удерживает областей другой стороны.")
        parts.append(f"Активных боёв на карте — {fights}.")
        return "\n".join(parts), " · ".join(forces) or "Ожидаем первый расчёт сервера."


def live_card(w):
    import simulation
    result = dict(w)
    with api._save_lock:
        result["front"], result["forces"] = describe(w)
        owners, names = agreements.owners(), agreements.area_names()
        ctrl = (simulation.clock() or {}).get("control", {})
        a, b = pair(w)
        result["control"] = json.dumps({
            side: [names[pid] for pid, controller in ctrl.items()
                   if controller == country and owners.get(pid) == enemy and pid in names]
            for side, country, enemy in (("A",a,b), ("B",b,a))
        }, ensure_ascii=False)
    return result


def verdict(wid, moves, staff, year):
    """The simulation is the only combat resolver. Never apply claimed captures or extra losses."""
    import simulation
    with api._save_lock, db.tx():
        w = db.war_get(wid)
        if not w or not any(set(pair(w)) == set(p) for p in world.wars()):
            return None, "война завершена"
        a, b = pair(w)
        now = time.time()
        last = w.get("last_verdict") or 0
        if not staff:
            since = last
            issued = (simulation.clock() or {}).get("issued", {}).get("|".join(sorted((a,b))), 0)
            starts = [datetime.fromisoformat(m["ts"]).timestamp() for m in moves]
            if issued > last:
                starts.append(issued)
            if starts and not last:
                since = min(starts)
            delay = C.WAR_VERDICT_COOLDOWN if starts or not last else C.WAR_IDLE_VERDICT_HOURS * 3600
            remaining = since + delay - now
            if remaining > 0:
                return None, f"до вердикта ещё {int(remaining // 60)+1} мин. Фронт доступен через /war"
        orders = pending()
        if any(orders.get(k, {}).get("foe") == foe for k,foe in ((a,b),(b,a))):
            return None, "сервер ещё не применил приказ. Дождись следующего игрового дня"
        if not (simulation.clock() or {}).get("day"):
            return None, "ожидаем первый игровой день на карте"
        front, forces = describe(w)
        turn = w["turn"] + 1
        title = f"Сводка №{turn} · {ISO_RU.get(a,a)} — {ISO_RU.get(b,b)}"
        db.war_update(wid, front, forces, front, turn, now, json.dumps({"source":"map"}))
        db.war_mark_processed([m["id"] for m in moves])
        db.add_fact("world_" + ISO_RU.get(a,a).lower(), title + "\n" + front, 0, "rp_war", year)
        mapnews.record("war", a, title, front)
        return (f"🗺 <b>{esc(title)}</b>\n{esc(front)}\n{esc(forces)}\n"
                f"Записано текстовых ходов — {len(moves)}. Захваты подтверждает сервер карты."), None
