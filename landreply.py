"""Territorial requests in Telegram use the same validated contracts as the map."""
import re
from collections import defaultdict

import agreements
import database as db
import miniapp_api as api
from histcountries import to_iso
from textutils import esc
from worldbank import ISO_RU

TRANSFER = re.compile(r"\b(?:переда(?:й(?:те)?|ть|чи|чу|ча|йте)|уступи(?:ть|те)?|отда(?:й(?:те)?|ть)|верн(?:и(?:те)?|уть))\b", re.I)
AUTONOMY = re.compile(r"(?:войти|вход\w*|вой\w*|вступ\w*|включ\w*|присоедин\w*|вхожден\w*|войд\w*|вош\w*)[^.!?]{0,100}в\s+состав|присоедин\w*\s+к\b",re.I)


def autonomous(text):
    return bool(AUTONOMY.search(text) and re.search("автоном",text,re.I))


def territorial(text):
    return TRANSFER.search(text) or AUTONOMY.search(text)


LAND = re.compile(r"\b(?:земл\w*|территор\w*|район\w*|област\w*|провинц\w*|край|округ\w*|[a-z]{3}-\d+)\b", re.I)
REPLY = re.compile(r"(да|нет|принять|отказать)\s+[#№]?(\d+)", re.I)


def norm(value):
    value = value.lower().replace("ё", "е").strip(" .!?:—«»\n")
    return re.sub(r"(ск|цк)(?:ую|ой|ая|ою)\b", r"\1ая", value)


def parse(text, target, requester=None):
    match = TRANSFER.search(text)
    if not match:
        return None
    tail = text[match.end():].strip(" :—-")
    tail = re.sub(r"^(?:(?:нам|мне|нашей стране|территори[юи]|земли|област[ьи]|провинци[юи])\b[\s:—-]*)+", "", tail, flags=re.I)
    sender = ISO_RU.get(requester, "")
    if sender.endswith("ия") and " " not in sender:
        tail = re.sub(r"^" + re.escape(sender[:-1]+"и") + r"\s+", "", tail, flags=re.I)
    current = agreements.owners()
    aliases = defaultdict(set)
    for pid, name in agreements.area_names().items():
        if current.get(pid) != target:
            continue
        name = norm(name)
        for key in (pid.lower(), name, re.sub(r" область$", "", name)):
            aliases[key].add(pid)
    parts = re.split(r"[,;\n]|\s+и\s+", tail, flags=re.I)
    keys = [norm(p) for p in parts if norm(p)]
    if not LAND.search(text) and not any(k in aliases for k in keys) and not tail[:1].isupper():
        return None
    if "?" in text or not keys or any(len(aliases[k]) != 1 for k in keys) or re.search(
            r"\b(?:не|если|взамен|вместо|или|обмен|отказыва\w*)\b", text, re.I):
        raise ValueError("Укажи точные названия областей через запятую или их коды. "
                         "Например, /otvet Болгария передай Силистренскую область, BGR-1439. "
                         "Для сложных условий выбери области в /app. Границы не изменены.")
    return {next(iter(aliases[k])): target for k in keys}


def describe(x):
    answer = agreements.decision_text(x)
    if x["status"] == "pending":
        answer += " Ждём решения игрока."
    elif x["status"] == "yes" and x.get("annex"):
        answer += " Границы на карте обновлены."
    elif x["status"] == "yes" and x["kind"] == "autonomy":
        answer += " Страна вошла в состав с автономией: её границы, правительство и армия сохранены."
    elif x["status"] == "no":
        answer += " Условия не вступили в силу."
    return f"🗺 <b>Договор №{x['id']}</b>\n{esc(answer)}\n{esc(x['terms'])}"


async def respond(uid, match):
    op = "yes" if match[1].lower() in ("да", "принять") else "no"
    x = await db.arun(agreements.submit, uid, dict(expectedPlayer=api._player_iso(uid), id=match[2], op=op))
    return describe(x)


async def demand(uid, target, text, key, bot):
    me, target = api._player_iso(uid), to_iso(target)
    if not territorial(text):
        return None
    token = f"{me}/{target}/{key}"
    for old in agreements.read()["items"].values():
        if old.get("telegramKey") == token:
            return describe(old)
    autonomy=autonomous(text)
    if AUTONOMY.search(text) and (not autonomy or re.search(r"\b(?:не|если|или)\b|\?",text,re.I)):
        raise ValueError("Уточните предложение. Для автономии укажите «войти в состав с автономией». Для уступки земель перечислите области.")
    areas = {} if autonomy else parse(text, target, me)
    if areas is None:
        return None
    if not me or me == target or api.players_map().get(me) != uid:
        raise ValueError("Выбери свою страну через /mycountry и укажи страну, у которой требуешь территории.")
    power = None
    if not api.players_map().get(target):
        state = await api.build_state(uid)
        power = agreements.strength(state["countries"], me, target)
    payload = dict(expectedPlayer=me, op="demand", to=target, areas=areas, annex=True)
    if autonomy:
        payload = dict(expectedPlayer=me, op="autonomy", to=target)
    x = await db.arun(agreements.submit, uid, payload, power, token)
    if x["status"] == "pending":
        await agreements.notify(bot, x)
    return describe(x)
