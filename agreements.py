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
LABEL = {"peace": "Мирная конференция", "demand": "Ультиматум", "loan": "Запрос займа"}


@lru_cache(maxsize=1)
def atlas():
    with gzip.open(Path(__file__).with_name("campaign_map.json.gz"), "rt", encoding="utf8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def area_names():
    return dict(zip(atlas()["ids"], atlas()["names"]))


def _base_owners(territory):
    data = atlas()
    year = int(db.get_setting("rp_start_year") or get_rp_datetime().get("year") or 1936)
    base = data["maps"][data["years"][str(min(max(year, 1900), 2026))]]
    result = dict(zip(data["ids"], base))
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
    a, b = (ISO_RU.get(x[k], x[k]) for k in ("a", "b"))
    status = x["status"]
    if status == "pending":
        return f"{a} направляет предложение стране {b}."
    if status == "cancelled":
        return f"{a} отзывает предложение для страны {b}."
    if status == "forgive":
        return f"{b} прощает долг стране {a}."
    if status == "repay":
        return f"{a} возвращает долг стране {b}."
    if x["kind"] == "loan":
        verb = "выдаёт заём" if status == "active" else "отказывает в займе"
        return f"{b} {verb} стране {a}."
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
    title = LABEL[x["kind"]]
    body = decision_text(x) + "\n" + x["terms"]
    if x["kind"] == "peace" and x["annex"]:
        # For a two-way exchange, state the recipient of each province.
        names = area_names()
        body = decision_text(x)
        for source, dest in ((x["a"], x["b"]), (x["b"], x["a"])):
            areas = [names[pid] for pid, owner in x["areas"].items() if owner == source]
            if areas:
                body += f"\n{ISO_RU.get(source,source)} → {ISO_RU.get(dest,dest)} · " + ", ".join(areas)
        if x["dmz"]:
            body += "\nДемилитаризация указанных областей."
        if x["puppet"]:
            body += "\nУсловие зависимости для страны " + ISO_RU.get(x["b"],x["b"])
    kind = "peace" if x["kind"] == "peace" else "diplomacy"
    mapnews.record(kind, x["a"], title, body)
    db.add_event(kind, [x["a"], x["b"]], title, body, 2, status="published")


def check(x):
    a,b = x["a"],x["b"]
    gone = world.annexed_map()
    if a in gone or b in gone:
        raise ValueError("Страна уже аннексирована")
    war = any(set(pair)=={a,b} for pair in world.wars())
    if x["kind"] == "peace" and not war:
        raise ValueError("Эти страны уже не воюют")
    if x["kind"] == "demand" and war:
        raise ValueError("Во время войны используйте мирную конференцию")
    if x["kind"] == "loan":
        return
    current = owners()
    for pid, owner in x["areas"].items():
        if current.get(pid) != owner or owner not in (a,b) or (owner == a and not war):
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


def decide(data, x, yes):
    import miniapp_api as api
    a,b = x["a"],x["b"]
    if yes:
        check(x)
        if x["kind"] == "loan":
            transfer(data,b,a,x["amount"])
        else:
            change = {}
            for pid,owner in x["areas"].items():
                if x["annex"]:
                    change[pid] = b if owner == a else a
                if x["dmz"]:
                    data["dmz"][pid] = True
            if change:
                api._update_map(api.TERR_KEY, change)
            if x["puppet"]:
                subjects = world._load("vassals", {})
                subjects[b] = a
                db.set_setting("vassals",json.dumps(subjects))
            if x["kind"] == "peace":
                world.end_war(a,b)
    x["status"] = "active" if yes and x["kind"]=="loan" else ("yes" if yes else "no")
    event(x)


def strength(countries, me, target):
    if not all(countries.get(k, {}).get("army") is not None for k in (me, target)):
        raise ValueError("Нет данных об армии")
    return [countries[k]["army"] for k in (me, target)]


async def notify(bot, item):
    import miniapp_api as api
    recipient = api.players_map().get(item["b"])
    if recipient and bot:
        try:
            await bot.send_message(recipient, LABEL[item["kind"]] + " · " + item["terms"] +
                                   f"\nПринять — /otvet да {item['id']}\nОтказать — /otvet нет {item['id']}"
                                   "\nИли открой /app → Дипломатия.")
        except Exception:
            import logging
            logging.getLogger(__name__).warning("Предложение сохранено, уведомление не доставлено")


def submit(uid, p, strength=None, telegram_key=None):
    import miniapp_api as api
    with api._save_lock, db.tx():
        me = api._player_iso(uid)
        if not me or me != p.get("expectedPlayer"):
            raise ValueError("Проверьте выбранную страну")
        data = read()
        op = p.get("op")
        if op in LABEL:
            to = p.get("to")
            if to not in ISO_RU or me == to:
                raise ValueError("Некорректная страна")
            target = api.players_map().get(to)
            if not target and (op != "demand" or not strength):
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
            terms = [ISO_RU.get(me,me)+" → "+ISO_RU[to]]
            if op == "loan":
                amount = round(float(p.get("amount") or 0),6)
                if not 0 < amount <= 10000:
                    raise ValueError("Укажите положительную сумму в млрд")
                x["amount"] = amount
                terms.append(f"Заёмщик {ISO_RU.get(me,me)}, кредитор {ISO_RU[to]}, {amount*1000:g} млн без процентов")
            else:
                for k, label in (("annex","передача областей"),("dmz","ДМЗ"),("puppet","зависимость всей страны "+ISO_RU[to])):
                    x[k] = p.get(k) is True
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
                    terms.append(f"{names.get(pid,pid)} ({owner})")
                if len(terms)==1:
                    terms.append("белый мир")
            x["terms"] = " · ".join(terms)
            check(x)
            data["items"][x["id"]] = x
            if target:
                event(x)
            if not target:
                count = sum(v==to for v in owners().values())
                share = len(x["areas"])/max(1,count)
                decide(data,x,strength[0] >= max(1,strength[1])*(1.4+2.6*share+int(x["puppet"])))
        else:
            x = data["items"].get(str(p.get("id")))
            if not x or me not in (x["a"],x["b"]):
                raise ValueError("Нет такого договора")
            if op=="yes" and not api.players_map().get(x["a"]):
                raise ValueError("У автора предложения больше нет страны")
            if x["status"]=="pending" and me==x["b"] and op in ("yes","no"):
                decide(data,x,op=="yes")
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
