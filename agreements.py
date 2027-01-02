"""Договоры кампании. Изменения и решения хранятся на сервере."""
import gzip
import json
import math
import time
from functools import lru_cache
from pathlib import Path

import database as db
import world
from rptime import get_rp_datetime
from worldbank import ISO_RU

KEY = "campaign_agreements"
LABEL = {"bundle":"Договор по предложению", "gift": "Подарок территорий", "request_land": "Просьба о передаче", "exchange": "Передача и обмен областями", "peace": "Мирная конференция", "demand": "Ультиматум", "loan": "Запрос займа"}


@lru_cache(maxsize=1)
def atlas():
    with gzip.open(Path(__file__).with_name("campaign_map.json.gz"), "rt", encoding="utf8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def area_names():
    return dict(zip(atlas()["ids"], atlas()["names"]))


def legacy_borders():
    # Keep a running pre-update campaign on the map in its saved V8 world.
    return db.get_setting("campaign_map_version") not in ("2","3","4") and bool(db.get_setting("simulation_world"))


def _base_owners(territory):
    data = atlas()
    year = int(db.get_setting("rp_start_year") or get_rp_datetime().get("year") or 1936)
    if legacy_borders():
        base = data["maps"][data["years"][str(min(max(year, 1900), 2026))]]
    else:
        from historical_maps import scenario
        moved = db.get_setting("campaign_map_year")           # мир мог перейти на границы другого года
        base = scenario(int(moved) if moved and str(moved).isdigit() else year)
    result = dict(zip(data["ids"], base))
    for i, code in world._load("campaign_preserved",{}).items():
        result[data["ids"][int(i)]]=code
    result.update(territory)
    return result


def owners():
    import miniapp_api as api
    annexed = world.annexed_map()
    return {pid: annexed.get(code, code) for pid, code in _base_owners(api._terr_all()).items()}


def map_changes(annexed):
    """Apply annexations on top of agreed transfers without overwriting their history."""
    import miniapp_api as api
    territory = api._terr_all()
    origins = {}
    if annexed:
        for pid, owner in _base_owners(territory).items():
            if owner in annexed:
                origins[pid] = owner
                territory[pid] = annexed[owner]
    return territory, origins


def read():
    return json.loads(db.get_setting(KEY) or '{"seq":0,"items":{},"dmz":{},"cash":{}}')


def view(iso):
    data = read()
    rows = [x for x in data["items"].values() if iso in (x["a"], x["b"])]
    return dict(items=rows, dmz=data["dmz"], subjects=world._load("vassals", {}),
                cash=data["cash"].get(iso, 0))


def decision_text(x):
    import campaign
    a, b = (campaign.name(x[k]) for k in ("a", "b"))
    status = x["status"]
    if status=="pending" and x["kind"]=="request_land":
        return f"{a} просит страну {b} передать территории."
    if status == "pending":
        return f"{a} направляет предложение стране {b}."
    if status == "cancelled":
        return f"{a} отзывает предложение для страны {b}."
    if status == "forgive":
        return f"{b} прощает долг стране {a}."
    if status == "repay":
        return f"{a} возвращает долг стране {b}."
    if status=="yes" and x["kind"]=="pact":
        return f"{a} и {b} заключили пакт о ненападении."
    if x["kind"] == "bundle" or x["kind"] in campaign.KINDS:
        verb = "принимает" if status=="yes" else "отклоняет"
        return f"{b} {verb} предложение страны {a}."
    if x["kind"] == "loan":
        verb = "выдаёт заём" if status == "active" else "отказывает в займе"
        return f"{b} {verb} стране {a}."
    if x["kind"] == "gift":
        return f"{a} безвозмездно передаёт территории стране {b}."
    if x["kind"] == "request_land":
        return (f"{b} соглашается передать территории стране {a}." if status=="yes"
                else f"{b} отклоняет просьбу страны {a} о передаче территорий.")
    if x["kind"] == "exchange":
        verb = "принимает" if status == "yes" else "отклоняет"
        return f"{b} {verb} предложение страны {a} о передаче областей."
    if x["kind"] == "peace":
        if status == "yes":
            return f"{a} и {b} заключают мир."
        return f"{b} отклоняет мирное предложение страны {a}. Война продолжается."
    if x["annex"]:
        if status == "yes":
            return f"{b} уступает территории стране {a}."
        if a.endswith("ия") and " " not in a:
            return f"{b} отказывает {a[:-1]}и в передаче земель."
        return f"{b} отклоняет требование о передаче земель. Инициатор — {a}."
    verb = "принимает" if status == "yes" else "отклоняет"
    return f"{b} {verb} ультиматум страны {a}."


def event(x):
    import mapnews
    import campaign
    title = (LABEL | campaign.KINDS)[x["kind"]]
    body = decision_text(x) + "\n" + x["terms"]
    if x["kind"] in ("peace", "exchange") and x["annex"]:
        # For a two-way exchange, state the recipient of each province.
        names = area_names()
        body = decision_text(x)
        for source, dest in ((x["a"], x["b"]), (x["b"], x["a"])):
            areas = [names[pid] for pid, owner in x["areas"].items() if owner == source]
            if areas:
                body += f"\n{campaign.name(source)} → {campaign.name(dest)} · " + ", ".join(areas)
        if x["dmz"]:
            body += "\nДемилитаризация указанных областей."
        if x["puppet"]:
            body += "\nУсловие зависимости для страны " + campaign.name(x["b"])
    kind = "peace" if x["kind"] == "peace" else "diplomacy"
    mapnews.record(kind, x["a"], title, body, other=x["b"], style="alliance" if x["kind"]=="alliance" else None)
    db.add_event(kind, [x["a"], x["b"]], title, body, 2, status="published")


def check(x):
    a,b = x["a"],x["b"]
    gone = world.annexed_map()
    if a in gone or b in gone:
        raise ValueError("Страна уже аннексирована")
    import campaign
    state=campaign.read()
    if x["kind"]=="peace" and campaign.conference_blocks(a,b,state):
        raise ValueError("Идёт раздел областей на мирной конференции")
    if x["kind"]=="autonomy" and any(k in campaign.frozen_states(state) for k in (a,b)):
        raise ValueError("До окончания конференции границы заморожены")
    if x["kind"] in campaign.KINDS:
        return campaign.validate(x)
    if x["kind"]!="loan" and any(k in campaign.frozen_states(state) for k in (a,b)):
        raise ValueError("Уже идёт мирная конференция")
    war = any(set(pair)=={a,b} for pair in world.wars())
    if x["kind"] == "peace" and not war:
        raise ValueError("Эти страны уже не воюют")
    if x["kind"] in ("demand", "exchange", "gift", "request_land") and war:
        raise ValueError("Во время войны используйте мирную конференцию")
    if x["kind"] == "loan":
        return
    if x["kind"] == "exchange" and (not x["annex"] or x["dmz"] or x["puppet"] or a not in x["areas"].values()):
        raise ValueError("Для передачи или обмена выберите хотя бы одну свою область")
    current = owners()
    if x["kind"] in ("gift","request_land","exchange"):
        import simulation
        if not x["areas"] or not x["annex"] or x["dmz"] or x["puppet"]:
            raise ValueError("Выберите территории без дополнительных условий")
        source = a if x["kind"]=="gift" else b
        if x["kind"]!="exchange" and any(k!=source for k in x["areas"].values()):
            raise ValueError("Выберите только области передающей стороны")
        control=(simulation.clock() or {}).get("control",{})
        if any(control.get(pid,k)!=k for pid,k in x["areas"].items()):
            raise ValueError("Нельзя передавать оккупированную область")
        remaining={k for pid,k in current.items() if pid not in x["areas"] and control.get(pid,k)==k}
        if not {a,b} <= remaining:
            raise ValueError("У каждой страны должна остаться своя область под её контролем")
    for pid, owner in x["areas"].items():
        if current.get(pid) != owner or owner not in (a,b) or (owner == a and x["kind"] == "demand"):
            raise ValueError("Владелец области изменился. Обновите карту")
    if x["puppet"] and x["annex"] and all(pid in x["areas"] for pid,owner in current.items() if owner==b):
        raise ValueError("Оставьте марионетке хотя бы одну область")
    if x["puppet"]:
        subjects = world._load("vassals", {})
        if a in subjects or b in subjects:
            raise ValueError("Невозможно установить зависимость при действующем вассалитете")


def transfer(data, payer, recipient, amount):
    import miniapp_api as api
    cash = data["cash"]
    saved = api._ctry_all().get(payer, {}).get("country", {})
    balance = float(saved.get("treasuryBase", 0)) + cash.get(payer, 0)
    if not math.isfinite(balance) or balance + 1e-8 < amount:
        raise ValueError("В казне недостаточно средств. Обновите данные в игре")
    for iso, diff in ((payer,-amount),(recipient,amount)):
        cash[iso] = round(cash.get(iso,0) + diff, 6)


def decide(data, x, yes, *, publish=True):
    import miniapp_api as api
    a,b = x["a"],x["b"]
    if yes and x["kind"]=="bundle":
        import treaties
        treaties.apply(data,x)
    elif yes:
        check(x)
        import campaign
        if x["kind"] in campaign.KINDS:
            campaign.ratify(data,x)
        elif x["kind"] == "loan":
            transfer(data,b,a,x["amount"])
        else:
            change = {}
            for pid,owner in x["areas"].items():
                if x["annex"]:
                    change[pid] = b if owner == a else a
                if x["dmz"]:
                    data["dmz"][pid] = True
            if change:
                api._handover(change)
                if x["kind"] in ("gift","request_land","exchange"): campaign.invalidate()
            if x["puppet"]:
                subjects = world._load("vassals", {})
                subjects[b] = a
                db.set_setting("vassals",json.dumps(subjects))
            if x["kind"] == "peace":
                campaign.end_conflict(a,b)
    x["status"] = "active" if yes and x["kind"]=="loan" else ("yes" if yes else "no")
    if publish:
        event(x)


def strength(countries, me, target):
    """Use normalized country keys and actual map troops if a ranking is incomplete."""
    import miniapp_api as api
    import simulation
    from histcountries import country_records, to_iso
    rows=country_records(countries)
    me,target=to_iso(me),to_iso(target)
    state=simulation.clock() or {}
    armies=country_records(api._army_all())
    def manpower(k):
        n=api._num(rows.get(k,{}).get("army"))
        if n is not None and n>=0:
            return n
        if k in state.get("manpower",{}):
            return state["manpower"][k]
        rec=armies.get(k) if k in api.players_map() else state.get("npc",{}).get(k)
        if rec is not None and "units" in rec:
            sizes={"tank":8000,"heavy":8000,"armcar":5000,"heli":6000,"art":7000,"cav":8000,"mtn":9000,"mar":9000}
            return sum(round(sizes.get(u.get("t"),10000)*min(1,max(0,u.get("st",1)))) for u in rec["units"])
        year=int(db.get_setting("rp_start_year") or get_rp_datetime().get("year") or 1936)
        return simulation.baseline_manpower(year).get(k)
    return [manpower(me),manpower(target),api._num(rows.get(target,{}).get("pop")) or 0]


@lru_cache(maxsize=1)
def _strategic_map():
    with gzip.open(Path(__file__).with_name("simulation_map.json.gz"), "rt", encoding="utf8") as f:
        rows = json.load(f)["provinces"]
    return {p["id"]: (p["vp"], tuple(rows[i]["id"] for i in p["neighbors"])) for p in rows}


def refusal(data, x, power):
    """Only a limited border concession can avert a credible invasion."""
    a, b = x["a"], x["b"]
    attack, defence = power[:2]
    population = power[2] if len(power) > 2 else 0
    if x["puppet"]:
        return "Правительство не согласится на потерю независимости."
    if b in {"RUS", "USA", "CHN"} or defence >= 500_000 or population >= 60_000_000:
        return "Держава готова защищать свои границы."
    if attack < 10_000 or attack < 8 * max(1, defence):
        return "Военная угроза недостаточна для уступок."
    current = owners()
    land = {pid for pid, owner in current.items() if owner == b}
    requested = set(x["areas"])
    if len(requested) * 5 > len(land):
        return "Требования затрагивают слишком большую часть страны."
    # Multiple senders and repeated requests must not bypass the concession limit.
    ceded = {pid for old in data["items"].values()
             if old["kind"] == "demand" and old["status"] == "yes" and old["b"] == b and old["annex"]
             for pid in old["areas"] if pid not in land}
    if x["annex"] and 5 * (len(ceded) + len(requested)) > len(land) + len(ceded):
        return "После прошлых уступок правительство исключает новые территориальные потери."
    geo = _strategic_map()
    if any(not any(current.get(q) == a for q in geo[pid][1]) for pid in requested):
        return "Нет прямой сухопутной угрозы запрошенным областям."
    value = sum(geo[pid][0] for pid in requested)
    total = sum(geo[pid][0] for pid in land)
    if value * 5 > total or any(geo[pid][0] >= 50 for pid in requested):
        return "Страна не отдаст ключевой промышленный или политический центр."
    pressure = min(20, attack / max(1, defence))
    required = 8 + 30 * len(requested) / len(land) + 30 * value / max(1, total)
    if x["annex"] and x["dmz"]:
        required += 3
    if pressure < required:
        return "Оборона предпочтительнее предложенных условий."
    return None


async def notify(bot, item):
    import miniapp_api as api
    import campaign
    recipient = api.players_map().get(item["b"])
    if recipient and bot:
        try:
            await bot.send_message(recipient, (LABEL | campaign.KINDS)[item["kind"]] + " · " + item["terms"] +
                                   f"\nПринять — /otvet да {item['id']}\nОтказать — /otvet нет {item['id']}"
                                   "\nИли открой /app → Дипломатия.")
        except Exception:
            import logging
            logging.getLogger(__name__).warning("Предложение сохранено, уведомление не доставлено")


def submit(uid, p, strength=None, telegram_key=None, *, vote=None):
    import miniapp_api as api
    with api._save_lock, db.contract_tx():
        me = api._player_iso(uid)
        if not me or me != p.get("expectedPlayer") or api.players_map().get(me)!=uid:
            raise ValueError("Проверьте выбранную страну")
        data = read()
        op = p.get("op")
        import campaign
        if op=="bundle":
            raise ValueError("Используйте /otvet ответом на пост")
        if op=="union":
            raise ValueError("Объединение доступно через национальный фокус")
        if op in LABEL or op in campaign.KINDS:
            to = p.get("to")
            if (to not in ISO_RU and to not in campaign.read().get("rebels",{})) or me == to:
                raise ValueError("Некорректная страна")
            target = api.players_map().get(to)
            if not target and (op not in campaign.KINDS and op not in ("demand","peace","gift","request_land") or op in ("demand","autonomy") and not strength):
                raise ValueError("Для этого нужен другой игрок")
            for old in data["items"].values():
                if telegram_key and old.get("telegramKey") == telegram_key:
                    return old
                if old["a"]==me and old["b"]==to and old["kind"]==op and old["status"]=="pending":
                    raise ValueError("Предложение уже ожидает ответа")
            data["seq"] += 1
            x = dict(id=str(data["seq"]),kind=op,a=me,b=to,status="pending",ts=time.time(),
                     areas={},puppet=False,dmz=False,annex=False)
            if telegram_key:
                x["telegramKey"] = telegram_key
            terms = [campaign.name(me)+" → "+campaign.name(to)]
            if op in campaign.KINDS:
                terms.append(campaign.terms(x,p))
            elif op == "loan":
                amount = round(float(p.get("amount") or 0),6)
                if not 0 < amount <= 10000:
                    raise ValueError("Укажите положительную сумму в млрд")
                x["amount"] = amount
                terms.append(f"Заёмщик {campaign.name(me)}, кредитор {campaign.name(to)}, {amount*1000:g} млн без процентов")
            else:
                for k, label in (("annex","передача областей"),("dmz","ДМЗ"),("puppet","зависимость всей страны "+campaign.name(to))):
                    x[k] = p.get(k) is True or (k=="annex" and op in ("gift","request_land"))
                    if x[k]:
                        terms.append(label)
                areas = p.get("areas",{})
                if not isinstance(areas,dict) or len(areas)>40:
                    raise ValueError("Выберите до 40 областей")
                if bool(areas) != (x["dmz"] or x["annex"]) or (op=="demand" and not areas and not x["puppet"]):
                    raise ValueError("Проверьте выбор областей и условий")
                x["areas"] = areas
                names = area_names()
                for pid,owner in areas.items():
                    dest = to if owner == me else me
                    direction = f"{owner} → {dest}" if x["annex"] else owner
                    terms.append(f"{names.get(pid,pid)} ({direction})")
                if len(terms)==1:
                    terms.append("белый мир")
            x["terms"] = " · ".join(terms)
            check(x)
            data["items"][x["id"]] = x
            if op=="gift":
                decide(data,x,True)
                campaign.notify(to,decision_text(x)+" "+x["terms"][:1000])
            elif target:
                event(x)
            else:
                if vote and vote[0]==campaign.diplomatic_context(me,to):
                    reason=None if vote[1] else vote[2]
                    x["reason"]=vote[2]
                else:
                    reason=campaign.answer(x,strength)
                if reason or x.get("reason"):
                    x["reason"]=reason or x["reason"]
                    x["terms"]+=" · "+x["reason"]
                decide(data, x, not reason)
        else:
            x = data["items"].get(str(p.get("id")))
            if not x or me not in (x["a"],x["b"]):
                raise ValueError("Нет такого договора")
            if op=="yes" and not api.players_map().get(x["a"]):
                raise ValueError("У автора предложения больше нет страны")
            if x["status"]=="pending" and me==x["b"] and op in ("yes","no"):
                decide(data,x,op=="yes")
                campaign.notify(x["a"],decision_text(x)+" "+x["terms"][:1000])
            elif x["status"]=="pending" and me==x["a"] and op=="cancel":
                x["status"]="cancelled"
                event(x)
            elif x["status"]=="active" and ((me==x["a"] and op=="repay") or (me==x["b"] and op=="forgive")):
                if op=="repay":
                    transfer(data,x["a"],x["b"],x["amount"])
                x["status"]=op
                event(x)
            else:
                raise ValueError("Действие недоступно или уже выполнено")
        db.set_setting(KEY,json.dumps(data,ensure_ascii=False,allow_nan=False))
        return x
