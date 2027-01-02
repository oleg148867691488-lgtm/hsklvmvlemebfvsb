"""
MINIAPP_API.PY — HTTP-мост между ботом и Telegram Mini App (папка «telegram miniapp»).

Мини-приложение — это карта и интерфейс, а данные мира (страна игрока, ВВП, бюджет,
население, армия, войны, союзы, аннексии, новости, стройка) берёт из бота — источника
правды. Файлы сайта остаются в своей папке (рядом с RPBOT), Flask отдаёт её как статику
по /miniapp/ — так сайт и бот живут вместе, но не перемешиваются.

Маршруты:
  POST /api/miniapp/auth    {initData}         → {ok, user_id, country, year}
  POST /api/miniapp/state   {initData} → снимок мира для мини-приложения
  POST /api/miniapp/agreement                 → переговоры и займы
  GET  /miniapp/<path>                          → статика мини-приложения (index.html и т.д.)

Проверка initData — по алгоритму Telegram (HMAC-SHA256 от токена бота), поэтому подменить
страну на клиенте нельзя: сервер сам отдаёт страну игрока из базы бота (/mycountry).
"""
import asyncio
import hashlib
import hmac
import logging
import json
import threading
import os
import urllib.parse

import config as C

log = logging.getLogger(__name__)

_LOOP = None
_APP_DIR = os.path.dirname(os.path.abspath(__file__))
MINIAPP_DIR = os.environ.get("MINIAPP_DIR", os.path.join(os.path.dirname(_APP_DIR), "telegram miniapp"))


def set_loop(loop):
    """Запомнить asyncio-цикл бота, чтобы Flask-поток мог считать экономику в нём."""
    global _LOOP
    _LOOP = loop


def _run(coro, timeout: float = 45.0):
    """Выполнить корутину в цикле бота (или в новом, если цикл недоступен).
    Таймаут с запасом: первый снимок экономики тянет данные World Bank."""
    loop = _LOOP
    if loop is not None and loop.is_running():
        return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout=timeout)
    return asyncio.run(coro)


def _self_origin() -> str:
    """Публичный адрес самого бота (Render): scheme://host. Пусто, если неизвестен."""
    raw = (os.environ.get("RENDER_EXTERNAL_URL") or getattr(C, "KEEPALIVE_URL", "") or "").strip()
    if not raw:
        return ""
    p = urllib.parse.urlsplit(raw)
    return f"{p.scheme}://{p.netloc}" if p.scheme and p.netloc else ""


def _sig_secret() -> bytes:
    token = getattr(C, "BOT_TOKEN", "") or os.environ.get("BOT_TOKEN", "") or ""
    return hashlib.sha256(("miniapp:" + token).encode("utf-8")).digest()


def sign_user(user_id) -> str:
    """Подпись user_id для ссылки мини-приложения.
    Обычная URL-кнопка в Telegram НЕ даёт initData, поэтому бот подписывает игрока сам."""
    return hmac.new(_sig_secret(), str(int(user_id)).encode("utf-8"), hashlib.sha256).hexdigest()[:24]


def verify_user_sig(user_id, sig) -> bool:
    if sig is None or user_id is None:
        return False
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return False
    return hmac.compare_digest(sign_user(uid), str(sig))


def public_link(user_id=None) -> str:
    """Ссылка на мини-приложение для кнопок бота и команды /app.

    Сайт живёт на отдельном хостинге (Cloudflare Workers), а API — у бота, поэтому в ссылку
    добавляется ?api=<адрес бота> (его подхватывает js/bot.js). Если адрес бота неизвестен,
    возвращается просто MINIAPP_URL (тогда API должен быть доступен на том же домене).
    Ссылка общая для всех игроков."""
    base = (getattr(C, "MINIAPP_URL", "") or "").strip()
    if not base:
        return ""
    parts = []
    origin = _self_origin()
    if origin and "api=" not in base:
        parts.append("api=" + urllib.parse.quote(origin, safe=""))
    if parts:
        base += ("&" if "?" in base else "?") + "&".join(parts)
    return base


# ---------------------------------------------------------------- игроки и запросы к ним

_BOT = None
ASKS_KEY = "miniapp_asks"
KIND_TITLES = {"access": "право прохода войск", "dock": "заход в порты", "nap": "пакт о ненападении",
               "ultimatum": "ультиматум"}


def set_bot(bot):
    """Запомнить бота (Application.bot), чтобы писать игрокам из Flask-потока."""
    global _BOT
    _BOT = bot


PRES_KEY = "miniapp_presence"
PRES_TTL = 14 * 86400                      # метка «игрок здесь» живёт 14 суток


def _pres_all() -> dict:
    """{uid: {"iso": ISO, "ts": время, "left": True?}} — кто за какую страну играет в мини-приложении."""
    import json
    try:
        import database as db
        raw = db.get_setting(PRES_KEY)
        data = json.loads(raw) if raw else {}
    except Exception:
        data = {}
    return data if isinstance(data, dict) else {}


def _pres_save_all(data: dict):
    import json
    import database as db
    try:
        db.set_setting(PRES_KEY, json.dumps(data, ensure_ascii=False))
    except Exception:
        log.exception("Не удалось сохранить присутствие игроков мини-приложения")


def _norm_iso(x) -> str:
    """Страна в современном ISO (исторические формы вроде H_KINGDOM_ROMANIA → ROU)."""
    s = str(x or "").strip().upper()
    if not s:
        return ""
    try:
        import histcountries
        return histcountries.to_iso(s) or s
    except Exception:
        return s


def _pres_fresh(rec) -> bool:
    """Живая метка присутствия: не «вышел» и не старше PRES_TTL."""
    import time as _t
    try:
        if not isinstance(rec, dict) or rec.get("left") or not rec.get("iso"):
            return False
        return (_t.time() - float(rec.get("ts") or 0)) <= PRES_TTL
    except Exception:
        return False


def _save_presence(uid: int, payload: dict) -> dict:
    """Обновить присутствие игрока по назначению в боте."""
    import time as _t
    iso = _norm_iso((payload or {}).get("country"))
    if not iso or len(iso) > 8:
        return {"ok": False, "error": "не указана страна"}
    data = _pres_all()
    rec = data.get(str(uid)) or {}
    if rec.get("left") and str(rec.get("iso") or "") == iso:
        return {"ok": False, "error": "ты вышел со страны — выбери другую (/mycountry)"}
    if iso != _player_iso(uid):
        return {"ok":False,"error":"Выбери страну через /mycountry"}
    data[str(uid)] = {"iso": iso, "ts": _t.time()}
    _pres_save_all(data)
    return {"ok": True, "country": iso}


def _player_iso(uid):
    """Страна игрока из /mycountry, приведённая к ISO."""
    try:
        import histcountries
        import world
        iso = world.mycountry(uid) if uid else None
        return histcountries.to_iso(iso) if iso and iso not in world.annexed_map() else None
    except Exception:
        return None


def players_map() -> dict:
    """{ISO: user_id} — страны, которыми играют живые люди (/mycountry)."""
    try:
        import world
        raw = world._load("mycountry", {}) or {}
    except Exception:
        raw = {}
    out = {}
    for uid, iso in (raw.items() if isinstance(raw, dict) else []):
        if not iso:
            continue
        try:
            u = int(uid)
        except (TypeError, ValueError):
            continue
        out.setdefault(_norm_iso(iso), u)
    gone = world.annexed_map()
    return {k: v for k, v in out.items() if k and k not in gone}


def _asks() -> list:
    import json
    try:
        import database as db
        raw = db.get_setting(ASKS_KEY)
        data = json.loads(raw) if raw else []
    except Exception:
        data = []
    return data if isinstance(data, list) else []


def _asks_save(rows: list):
    import json
    import database as db
    try:
        db.set_setting(ASKS_KEY, json.dumps(rows[-80:], ensure_ascii=False))
    except Exception:
        log.exception("Не удалось сохранить запросы мини-приложения")


async def _notify_ask(ask: dict):
    """Написать игроку-адресату в Telegram: просьба (проход/порты/пакт) или ультиматум + кнопки."""
    bot = _BOT
    if bot is None:
        return
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    kind = ask.get("kind")
    if kind == "ultimatum":
        days = int(ask.get("days") or 120)
        names = ", ".join(ask.get("names") or []) or ask.get("text") or "области"
        txt = (f"📨 <b>УЛЬТИМАТУМ</b> от <b>{ask['from_name']}</b> (игрок) к <b>{ask['to_name']}</b>\n\n"
               f"Отдать области: <b>{names}</b>\n"
               f"Срок: {days} дн. РП. Отказ или молчание — война.\n"
               "Ответь кнопкой — ответ придёт в мини-приложение.")
        yes_t, no_t = "✅ Уступить области", "❌ Отклонить (война)"
    else:
        txt = (f"🤝 <b>{ask['from_name']}</b> (игрок) просит у <b>{ask['to_name']}</b>: "
               f"{KIND_TITLES.get(kind, kind)}.\n"
               + (f"<i>{ask.get('text')}</i>\n" if ask.get("text") else "")
               + "Ответь кнопкой — он придёт в мини-приложение.")
        yes_t, no_t = "✅ Дать", "❌ Отказать"
    kb = InlineKeyboardMarkup([[InlineKeyboardButton(yes_t, callback_data=f"ma:yes:{ask['id']}"),
                                InlineKeyboardButton(no_t, callback_data=f"ma:no:{ask['id']}")]])
    try:
        await bot.send_message(int(ask["to_uid"]), txt, parse_mode="HTML", reply_markup=kb)
    except Exception:
        log.exception("Мини-приложение: не удалось отправить запрос игроку %s", ask.get("to_uid"))


async def _create_ask(uid: int, payload: dict) -> dict:
    import time as _t
    kind = str((payload or {}).get("kind") or "").strip().lower()
    to_iso = str((payload or {}).get("to") or "").strip().upper()
    text = str((payload or {}).get("text") or "")[:200]
    if kind not in KIND_TITLES:
        return {"ok": False, "error": "неизвестный тип запроса"}
    frm = _player_iso(uid)
    if not frm:
        return {"ok": False, "error": "у тебя не выбрана страна (/mycountry)"}
    to_uid = players_map().get(to_iso)
    if to_iso == frm:
        return {"ok": False, "error": "это твоя страна"}
    if not to_uid:
        return {"ok": False, "error": f"страна {to_iso} не под управлением игрока: "
                                      f"он должен открыть мини-приложение или задать /mycountry"}
    rows = _asks()
    for a in rows:                                        # не дублируем ожидающий запрос
        if a.get("status") == "pending" and a.get("from") == frm and a.get("to") == to_iso and a.get("kind") == kind:
            return {"ok": True, "id": a.get("id")}
    from worldbank import ISO_RU
    ids = [int(a.get("id") or 0) for a in rows if str(a.get("id") or "").isdigit()]
    aid = (max(ids) if ids else 0) + 1
    ask = {"id": aid, "from": frm, "to": to_iso, "from_name": ISO_RU.get(frm, frm),
           "to_name": ISO_RU.get(to_iso, to_iso), "kind": kind, "text": text,
           "from_uid": int(uid), "to_uid": int(to_uid), "status": "pending", "ts": _t.time()}
    if kind == "ultimatum":
        provs = [str(x)[:32] for x in ((payload or {}).get("provs") or []) if x][:12]
        names = [str(x)[:40] for x in ((payload or {}).get("names") or []) if x][:12]
        if not provs:
            return {"ok": False, "error": "не указаны области ультиматума"}
        try:
            days = max(10, min(365, int((payload or {}).get("days") or 120)))
        except (TypeError, ValueError):
            days = 120
        ask["provs"] = provs
        ask["names"] = names
        ask["days"] = days
        ask["text"] = ", ".join(names)[:200] or text
    rows.append(ask)
    _asks_save(rows)
    await _notify_ask(ask)
    return {"ok": True, "id": aid}


async def ask_callback(update, context):
    """Кнопки под запросом из мини-приложения: ma:yes:<id> / ma:no:<id> (ответ игрока)."""
    q = getattr(update, "callback_query", None)
    if not q:
        return
    parts = (q.data or "").split(":")
    if len(parts) < 3 or parts[0] != "ma" or parts[1] not in ("yes", "no"):
        return
    try:
        aid = int(parts[2])
    except ValueError:
        return
    rows = _asks()
    ask = next((a for a in rows if int(a.get("id") or 0) == aid), None)
    if not ask:
        await q.answer("Запрос уже неактуален", show_alert=True)
        return
    if int(q.from_user.id) != int(ask.get("to_uid") or 0):
        await q.answer("Этот запрос адресован другому игроку", show_alert=True)
        return
    if ask.get("status") != "pending":
        await q.answer("Ты уже ответил на этот запрос", show_alert=True)
        return
    import time as _t
    ask["status"] = parts[1]
    ask["answered_at"] = _t.time()
    _asks_save(rows)
    try:
        await q.answer("Разрешено" if parts[1] == "yes" else "Отказано")
    except Exception:
        pass
    try:
        if ask.get("kind") == "ultimatum":
            head = f"📨 <b>УЛЬТИМАТУМ</b> {ask['from_name']} → {ask['to_name']}"
            tail = "✅ <b>Области уступлены</b>" if parts[1] == "yes" else "❌ <b>Отклонено — война</b>"
        else:
            head = f"🤝 <b>{ask['from_name']}</b> → <b>{ask['to_name']}</b>: {KIND_TITLES.get(ask['kind'], ask['kind'])}"
            tail = "✅ <b>Разрешено</b>" if parts[1] == "yes" else "❌ <b>Отказано</b>"
        await q.edit_message_text(head + "\n" + tail, parse_mode="HTML")
    except Exception:
        pass


# ---------------------------------------------------------------- границы: смена владельца областей (уступки/мир)

TERR_KEY = "miniapp_territory"


# Flask threads update shared JSON dictionaries in the settings cache.
_save_lock = threading.RLock()


def _read_map(key: str) -> dict:
    import database as db
    raw = db.get_setting(key)
    data = {} if raw is None else json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"Invalid saved map: {key}")
    return data


def _update_map(key: str, changes: dict, limit: int = 0, *, source=None) -> bool:
    import database as db
    with _save_lock:
        data = _read_map(key)
        if source and source.get("pageId") and isinstance(source.get("writeSeq"), int):
            page = str(source["pageId"])[:64]
            seq = source["writeSeq"]
            for iso, record in changes.items():
                previous = data.get(iso) or {}
                if previous.get("pageId") == page and previous.get("writeSeq", 0) >= seq:
                    return False
                record.update(pageId=page, writeSeq=seq)
        data.update(changes)
        raw = json.dumps(data, ensure_ascii=False, allow_nan=False)
        if limit and len(raw) > limit:
            return False
        db.set_setting(key, raw)
        return True


def _terr_all() -> dict:
    return _read_map(TERR_KEY)


def _handover(changes):
    """Update title and clear obsolete occupation before the next simulation tick."""
    import database as db
    import simulation
    with _save_lock, db.tx():
        _update_map(TERR_KEY, changes)
        if not changes:
            return
        current = simulation.clock()
        if current:
            for pid in changes:
                current.get("control", {}).pop(pid, None)
            import agreements
            ids = agreements.atlas()["ids"]
            current["battles"] = [b for b in current.get("battles", [])
                                  if ids[b["prov"]] not in changes]
            db.set_setting(simulation.CLOCK, simulation.encode(current))


def _save_territory(uid: int, payload: dict) -> dict:
    """Смена владельца областей (уступки по ультиматумам, мир): [{p: 'POL-1039', to: 'DEU'}].
    Общая карта границ для всех игроков (state.territory)."""
    iso = _player_iso(uid)
    if not iso:
        return {"ok": False, "error": "у тебя не выбрана страна (/mycountry)"}
    if (payload or {}).get("expectedPlayer", iso) != iso:
        return {"ok": False, "error": "Страна изменилась. Открой игру заново."}
    import agreements
    import world
    current, players = agreements.owners(), players_map()
    gone = world.annexed_map()
    data = {}
    n = 0
    for ch in ((payload or {}).get("changes") or [])[:200]:
        if not isinstance(ch, dict):
            continue
        pid = str(ch.get("p") or "")[:32]
        to = str(ch.get("to") or "").strip().upper()[:8]
        if not pid or not to:
            continue
        owner = current.get(pid)
        if to in gone:
            return {"ok":False,"error":"Страна уже аннексирована"}
        if to != owner and (world.at_war(owner) or world.at_war(to)):
            return {"ok":False,"error":"Во время войны границы меняются через мирную конференцию"}
        if (owner in players and owner != iso) or (to in players and to != iso):
            return {"ok":False,"error":"Передача между игроками только по договору"}
        data[pid] = to
        n += 1
    _handover({pid: to for pid, to in data.items() if current.get(pid) != to})
    return {"ok": True, "n": n}


# ---------------------------------------------------------------- «своё» состояние страны (постройки, науки, стройка…)

CTRY_KEY = "miniapp_country"


def _ctry_all() -> dict:
    return _read_map(CTRY_KEY)


def _clean_army(raw) -> dict:
    """Армии, генералы, планы и операции игрока из мини-аппа — хранятся на боте, чтобы не терялись
    после обновления страницы/перезахода (localStorage может не сохраниться)."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    if isinstance(raw.get("divisionIds"), list):
        out["divisionIds"] = [str(d) for d in raw["divisionIds"]]
    armies = raw.get("armies")
    if isinstance(armies, dict):
        out["armies"] = {str(aid)[:16]: a for aid, a in list(armies.items())[:60] if isinstance(a, dict)}
    gens = raw.get("generals")
    if isinstance(gens, dict):
        out["generals"] = {str(gid)[:16]: g for gid, g in list(gens.items())[:200] if isinstance(g, dict)}
    rosters = raw.get("rosters")
    if isinstance(rosters, dict):
        out["rosters"] = {str(k)[:64]: [str(x)[:16] for x in (v or []) if x][:40]
                          for k, v in list(rosters.items())[:40] if isinstance(v, (list, tuple))}
    ops = raw.get("ops")
    if isinstance(ops, (list, tuple)):
        out["ops"] = [o for o in list(ops)[:40] if isinstance(o, dict)]
    seqs = raw.get("seqs")
    if isinstance(seqs, dict):
        try:
            out["seqs"] = {k: int(seqs.get(k) or 1) for k in ("army", "gen", "op")}
        except (TypeError, ValueError):
            pass
    return out


def _occupation():
    import simulation
    return (simulation.clock() or {}).get("control", {})


def _control_overrides():
    import agreements
    import world
    territory, _ = agreements.map_changes(world.annexed_map())
    return {**territory, **_occupation()}


def _save_country(uid: int, payload: dict) -> dict:
    """Сохранить «своё» состояние страны игрока из мини-аппа: постройки в областях и данные страны
    (науки, стройка, производство, законы и т.п.) — восстанавливается при входе с любого устройства."""
    import json
    import time as _t
    iso = _player_iso(uid)
    if not iso:
        return {"ok": False, "error": "у тебя не выбрана страна (/mycountry)"}
    if (payload or {}).get("expectedPlayer", iso) != iso:
        return {"ok": False, "error": "Страна изменилась. Открой игру заново."}
    c = (payload or {}).get("country")
    if not isinstance(c, dict):
        c = {}
    for k in ("money", "gdp", "population", "stability"):     # эти числа — из экономики бота
        c.pop(k, None)
    b = (payload or {}).get("buildings")
    if not isinstance(b, dict):
        b = {}
    clean_b = {}
    control = _control_overrides()
    for pid, rec in list(b.items())[:3000]:
        if control.get(pid, iso) != iso:
            continue
        if isinstance(rec, dict):
            clean_b[str(pid)[:32]] = {str(k)[:16]: v for k, v in list(rec.items())[:40]
                                      if isinstance(v, (int, float))}
    if "templates" in c:
        templates=c["templates"]
        if not isinstance(templates,list) or any(
                not isinstance(t,dict) or not isinstance(t.get("id"),str)
                or not isinstance(t.get("reg"),list) or len(t["reg"])>20
                or not isinstance(t.get("sup"),list) or len(t["sup"])>5
                or any(x is not None and not isinstance(x,str) for x in t["reg"]+t["sup"])
                for t in templates) or len({t["id"] for t in templates})!=len(templates):
            return {"ok":False,"error":"Некорректный состав шаблона"}
        existing=_ctry_all().get(iso,{}).get("country",{})
        used={row.get("tplId") for row in existing.get("training",[])+_army_all().get(iso,{}).get("units",[]) if isinstance(row,dict)}
        new={t["id"]:t for t in templates}
        for old in existing.get("templates",[]):
            if old["id"] in used and any(new.get(old["id"],{}).get(field)!=old.get(field) for field in ("reg","sup")):
                return {"ok":False,"error":"Шаблон в использовании. Создайте копию."}
    if "extraLines" in c:
        lines=c["extraLines"]
        if not isinstance(lines,list):
            return {"ok":False,"error":"Некорректный список производственных линий"}
        def fraction(x,limit):
            return type(x) in (int,float) and 0<=x<=limit
        for line in lines:
            if (not isinstance(line,dict) or line.get("cat") not in ("weapon","armored","truck","tank","helicopter","aircraft","ship")
                    or not isinstance(line.get("design"),str) or len(line["design"])>128
                    or type(line.get("count")) is not int or not 0<=line["count"]<=100000
                    or not fraction(line.get("partial",0),.101)
                    or not fraction(line.get("eff",.25),2)):
                return {"ok":False,"error":"Проверьте выбранное оборудование и число заводов"}
    theatre=c.pop("theatre",None)
    if isinstance(theatre,dict):
        clean=c["theatre"]={}
        group_ids=set()
        for pid,t in theatre.items():
            if pid not in clean_b or not isinstance(t,dict):
                continue
            row=clean[pid]={}
            row["ships"]=max(0,min(100000,t["ships"])) if type(t.get("ships")) is int else 0
            row["shipMission"]=str(t.get("shipMission") or "")[:30]
            groups=t.get("groups",[])
            if not isinstance(groups,list):
                return {"ok":False,"error":"Некорректный список эскадр"}
            left=row["ships"]
            for g in groups:
                if not isinstance(g,dict):
                    return {"ok":False,"error":"Проверьте состав эскадр"}
                num,n,zone,mission,trip=(g.get(key) for key in ("id","n","zone","mission","trip"))
                if (type(num) is not int or not 1<=num<=100000 or num in group_ids
                        or type(n) is not int or not 1<=n<=left or mission not in ("patrol","strike","escort")
                        or zone is not None and (type(zone) is not int or not 0<=zone<109)):
                    return {"ok":False,"error":"Проверьте число кораблей и приказы эскадрам"}
                left-=n
                group_ids.add(num)
                if trip is not None:
                    if not isinstance(trip,dict):
                        return {"ok":False,"error":"Нет маршрута эскадры"}
                    path,days,total,port=(trip.get(key) for key in ("path","days","total","port"))
                    if (not isinstance(path,list) or not 1<=len(path)<=109
                            or any(type(z) is not int or not 0<=z<109 for z in path)
                            or type(days) is not int or type(total) is not int or not 1<=days<=total<=10000
                            or port is not None and (type(port) is not int or not 0<=port<2413)):
                        return {"ok":False,"error":"Некорректный маршрут эскадры"}
                    trip=dict(path=path,days=days,total=total,port=port)
                row.setdefault("groups",[]).append(dict(id=num,n=n,zone=zone,mission=mission,trip=trip))
            order=t.get("seaOrder")
            if (isinstance(order,dict) and row["ships"] and type(order.get("zone")) is int
                and 0<=order["zone"]<109 and type(order.get("days")) is int and 0<=order["days"]<=365):
                row["seaOrder"]=dict(owner=iso,zone=order["zone"],days=order["days"])
            for field in ("air","missions","airTargets"):
                part=t.get(field)
                if isinstance(part,dict):
                    row[field]={key:v for key,v in part.items() if key.isalpha() and len(key)<20 and
                        ((field=="missions" and type(v) is str and len(v)<30) or
                         (field!="missions" and type(v) is int and 0<=v<=100000))}
    raw_army = payload.get("army", {})
    if not isinstance(raw_army, dict):
        return {"ok": False, "error": "Некорректные данные армии"}
    army = _clean_army(raw_army)
    if (len(json.dumps(army, ensure_ascii=False)) > 400_000 or
            any(army.get(k) != raw_army[k] for k in ("armies", "generals", "rosters", "ops", "divisionIds")
                if k in raw_army)):
        return {"ok": False, "error": "Армия не помещается в сохранение или содержит неверные данные"}
    record = {"ts": _t.time(), "country": c, "buildings": clean_b, "army": army}
    if not _update_map(CTRY_KEY, {str(iso): record}, limit=2_500_000, source=payload):
        return {"ok": False, "error": "Превышен лимит сохранения или уже получены более свежие данные"}
    return {"ok": True, "ts": record["ts"], "buildings": len(clean_b), "armies": len(army.get("armies") or {})}


# ---------------------------------------------------------------- расположение дивизий игроков (видно другим)

ARMY_KEY = "miniapp_army"


def _army_all() -> dict:
    return _read_map(ARMY_KEY)


def _save_army(uid: int, payload: dict) -> dict:
    """Сохранить расположение дивизий игрока (провинции карты мини-аппа: id вида 'DEU-741').
    Другие игроки видят эти юниты и их маршруты на карте (state.armies)."""
    import time as _t
    iso = _player_iso(uid)
    if not iso:
        return {"ok": False, "error": "у тебя не выбрана страна (/mycountry)"}
    if (payload or {}).get("expectedPlayer", iso) != iso:
        return {"ok": False, "error": "Страна изменилась. Открой игру заново."}
    units = []
    incoming = (payload or {}).get("units") or []
    if not isinstance(incoming, list) or len(incoming) > 2000:
        return {"ok":False,"error":"Некорректный список дивизий или превышен лимит 2000"}
    control = _control_overrides()
    import agreements
    dmz = agreements.read()["dmz"]
    if control or dmz:
        previous = (_army_all().get(iso) or {}).get("units", [])
        existing = {(u.get("id"), u["p"]) for u in previous if u.get("id")}
    for u in incoming:
        if not isinstance(u, dict):
            continue
        p = str(u.get("p") or "")[:32]
        if not p:
            continue
        if (dmz.get(p) or control.get(p, iso) != iso) and (str(u.get("id") or ""), p) not in existing:
            return {"ok": False, "conflict": True, "error": "Контроль провинции изменился"}
        rec = {"p": p, "t": str(u.get("t") or "inf")[:12]}
        if u.get("id"):
            rec["id"] = str(u["id"])[:48]
        if u.get("tplId"):
            rec["tplId"] = str(u["tplId"])[:64]
        if u.get("m"):
            rec["m"] = str(u.get("m"))[:32]
            if isinstance(u.get("progress"), (int,float)):
                rec["progress"] = min(1,max(0,u["progress"]))
            if u.get("sea") or u.get("air"):
                rec["sea"] = bool(u.get("sea"))
                rec["air"] = bool(u.get("air"))
        try:
            rec["st"] = max(0.0, min(1.0, float(u.get("st") if u.get("st") is not None else 1)))
        except (TypeError, ValueError):
            rec["st"] = 1.0
        plan=u.get("landing")
        if isinstance(plan,dict) and all(type(plan.get(k)) is int and 0<=plan[k]<50000 for k in ("from","to")):
            rec["landing"]={"from":plan["from"],"to":plan["to"],"friendly":bool(plan.get("friendly"))}
            if isinstance(plan.get("foe"),str) and 0<len(plan["foe"])<=40:
                rec["landing"].update(foe=plan["foe"],wait=bool(plan.get("wait")))
        units.append(rec)
    ts = _t.time()
    if not _update_map(ARMY_KEY, {str(iso): {"ts": ts, "units": units}}, source=payload):
        return {"ok": False, "error": "Уже получены более свежие позиции дивизий"}
    return {"ok": True, "n": len(units), "ts": ts}


def verify_init_data(init_data: str, bot_token: str = None, max_age: float = 0):
    """Проверить подпись Telegram WebApp.initData. Возвращает dict данных (включая user) или None."""
    token = bot_token or getattr(C, "BOT_TOKEN", "") or os.environ.get("BOT_TOKEN", "")
    if not init_data or not token:
        return None
    try:
        pairs = urllib.parse.parse_qsl(init_data, keep_blank_values=True)
    except ValueError:
        return None
    data = dict(pairs)
    got_hash = data.pop("hash", "")
    if not got_hash:
        return None
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", token.encode("utf-8"), hashlib.sha256).digest()
    calc = hmac.new(secret, check.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc, got_hash):
        return None
    import json
    import time
    if max_age:
        try:
            if not -60 <= time.time() - int(data.get("auth_date")) <= max_age:
                return None
        except (TypeError, ValueError):
            return None
    try:
        data["user"] = json.loads(data.get("user") or "{}")
    except ValueError:
        data["user"] = {}
    return data


def user_id_from_request(payload: dict):
    """Игрок определяется только по данным Telegram."""
    p = payload or {}
    init_data = p.get("initData")
    if init_data:
        data = verify_init_data(str(init_data), max_age=86400)
        if not data:
            return None, "initData не прошёл проверку подписи"
        uid = (data.get("user") or {}).get("id")
        return (int(uid), None) if uid else (None, "в initData нет user.id")
    return None, "Открой игру кнопкой /app в личном чате с ботом"


# ---------------------------------------------------------------- снимок мира

def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f or f in (float("inf"), float("-inf")):
        return None
    return f


async def build_state(user_id: int) -> dict:
    """Снимок РП-мира для мини-приложения: числа, войны, союзы, аннексии, новости, стройка."""
    import time

    import database as db
    import economy
    import world
    from rptime import get_rp_datetime
    from histcountries import campaign_name, country_records

    rp = get_rp_datetime()
    year = int(rp.get("year") or economy.current_year())
    snap = await economy.snapshot(year)
    tension = world.tension()

    countries = {}
    for iso, row in country_records(snap.get("countries") or {}).items():
        countries[iso] = {
            "name": campaign_name(iso, year),
            "gdp": _num(row.get("gdp")), "gdp_pc": _num(row.get("gdp_pc")),
            "pop": _num(row.get("pop")), "army": _num(row.get("army")),
            "budget": _num(row.get("budget")), "revenue": _num(row.get("revenue")),
            "expenses": _num(row.get("expenses")), "debt": _num(row.get("debt")),
            "debt_pct": _num(row.get("debt_pct")), "military": _num(row.get("military")),
            "milex": _num(row.get("milex")),
            "stability": _num(row.get("stability")), "tension": _num(tension.get(iso, 0.0)) or 0.0,
            "growth": _num(row.get("growth")), "real_year": int(row.get("real_year") or 0),
            "base_year": int(row.get("base_year") or snap.get("base_year") or 0),
            "historical": bool(row.get("historical")), "forecast": bool(row.get("forecast")),
            "annexed": row.get("annexed") or [],
        }

    import campaign
    news = []
    try:
        rows = db.get_world_events(40, 0, None)
        for ev in reversed(rows):                       # старые сверху, новые снизу
            news.append({"id": ev.get("id"), "ts": ev.get("ts"), "kind": ev.get("kind") or "",
                         "country": ev.get("country") or "", "severity": ev.get("severity") or 0,
                         "year": ev.get("rp_year"), "text": ev.get("text") or ""})
    except Exception:
        log.debug("Не удалось прочитать мировые новости", exc_info=True)

    constructions = []
    try:
        for iso, rows in (world._load("country_projects", {}) or {}).items():
            for p in (rows if isinstance(rows, list) else []):
                if isinstance(p, dict):
                    constructions.append({"iso": iso, "label": p.get("label") or p.get("name") or "",
                                          "title": p.get("title") or "", "domain": p.get("domain") or "",
                                          "status": p.get("status") or "active"})
    except Exception:
        log.debug("Не удалось прочитать стройку для мини-приложения", exc_info=True)

    import agreements
    import simulation
    with _save_lock:
        assigned = world.mycountry(user_id) if user_id else None
        annexed=world.annexed_map()
        players=players_map()
        player=assigned if assigned not in annexed else None
        deals=agreements.view(player)
        campaign.rates(countries)
        diplomacy = campaign.view(player)
        allies = diplomacy["allies"]
        wars = [[a,b] for a,b in world.wars() if a not in annexed and b not in annexed]
        server_clock = simulation.clock()
        if server_clock:
            server_clock.pop("issued", None)
        territory, origins = agreements.map_changes(annexed)
        army_records = {iso: rec for iso, rec in country_records(_army_all()).items() if iso not in annexed}
        own_record = country_records(_ctry_all()).get(str(player)) if player else None
    asks = [a for a in _asks() if player and (a.get("from") == player or a.get("to") == player)][-20:]
    return {
        "ok": True, "ts": time.time(),
        "rp": {"year": rp.get("year"), "startYear": int(db.get_setting("campaign_map_year") or db.get_setting("rp_start_year") or year),
               "legacyBorders": agreements.legacy_borders(), "preserved": world._load("campaign_preserved",{}),
               "month": rp.get("month"), "day": rp.get("day"),
               "hour": rp.get("hour"), "full": rp.get("full"),
               "days_to_new_year": rp.get("days_to_new_year")},
        "user": {"id": user_id, "country": player or None, "annexedBy": annexed.get(assigned)},
        "campaign": diplomacy, "agreements": deals, "players": players, "asks": asks, "armies": army_records,
        "territory": territory, "annexOrigins": origins,
        "mydata": own_record, "simulation": server_clock,
        "countries": countries, "wars": wars, "allies": allies, "annexed": annexed,
        "news": news, "constructions": constructions,
        "source": {"anchor": int(snap.get("anchor") or 0), "base_year": int(snap.get("base_year") or 0),
                   "real_year": int(snap.get("real_year") or 0)},
    }


# ---------------------------------------------------------------- Flask

def _save_current(fn, uid, payload):
    import simulation
    with _save_lock:
        server = simulation.clock()
        if server and payload.get("revision") != server["revision"]:
            return dict(ok=False, conflict=True, error="Игровой день изменился. Обновите карту.")
        return fn(uid, payload)


def init_app(web):
    """Зарегистрировать маршруты мини-приложения в Flask-приложении бота."""
    from flask import jsonify, request, send_from_directory

    @web.after_request
    def miniapp_cors(resp):                              # CORS для /api/miniapp/* (если сайт хостится отдельно)
        try:
            if request.path.startswith("/api/miniapp"):
                resp.headers["Access-Control-Allow-Origin"] = os.environ.get("MINIAPP_CORS", "*")
                resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
                resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
                resp.headers["Cache-Control"] = "no-store"
        except Exception:
            pass
        return resp

    def _state_resp(uid: int):
        try:
            data = _run(build_state(uid))
        except Exception as e:
            log.exception("Мини-приложение: не удалось собрать состояние")
            return jsonify({"ok": False, "error": f"{type(e).__name__}: {e}"}), 500
        return jsonify(data)

    @web.route("/api/miniapp/auth", methods=["POST"])
    def miniapp_auth():
        uid, err = user_id_from_request(request.get_json(silent=True) or {})
        if err:
            return jsonify({"ok": False, "error": err}), 400
        import world
        from rptime import get_rp_datetime
        rp = get_rp_datetime()
        return jsonify({"ok": True, "user_id": uid, "country": world.mycountry(uid) or None,
                        "year": rp.get("year") or None})

    @web.route("/api/miniapp/state", methods=["POST"])
    def miniapp_state_post():
        uid, err = user_id_from_request(request.get_json(silent=True) or {})
        if err:
            return jsonify({"ok": False, "error": err}), 400
        if (request.get_json(silent=True) or {}).get("visible"):
            import campaign
            campaign.touch(uid)
        return _state_resp(uid)

    def save_current(fn, uid, payload):
        result = _save_current(fn, uid, payload)
        return jsonify(result), 409 if result.get("conflict") else 200

    @web.route("/api/miniapp/country", methods=["POST"])
    def miniapp_country():
        payload = request.get_json(silent=True) or {}
        uid, err = user_id_from_request(payload)
        if err:
            return jsonify({"ok": False, "error": err}), 400
        try:
            return save_current(_save_country, uid, payload)
        except Exception as e:
            log.exception("Мини-приложение: не удалось сохранить данные страны")
            return jsonify({"ok": False, "error": f"{type(e).__name__}: {e}"}), 500

    @web.route("/api/miniapp/campaign", methods=["POST"])
    def miniapp_campaign():
        import campaign
        payload = request.get_json(silent=True) or {}
        uid, err = user_id_from_request(payload)
        if err:
            return jsonify(ok=False,error=err),400
        try:
            return jsonify(ok=True,message=campaign.act(uid,payload))
        except (ValueError,TypeError) as exc:
            return jsonify(ok=False,error=str(exc)),400

    @web.route("/api/miniapp/territory", methods=["POST"])
    def miniapp_territory():
        payload = request.get_json(silent=True) or {}
        uid, err = user_id_from_request(payload)
        if err:
            return jsonify({"ok": False, "error": err}), 400
        try:
            # A cached pre-campaign client cannot bypass a gift, request or settlement.
            with _save_lock:
                import agreements
                current = agreements.owners()
                for change in payload.get("changes") or []:
                    if (not isinstance(change,dict) or change.get("p") not in current
                            or change.get("to") != current[change["p"]]):
                        return jsonify(ok=False,error="Для передачи областей откройте дипломатию и подтвердите решение."),400
                return jsonify(_save_territory(uid, payload))
        except Exception as e:
            log.exception("Мини-приложение: не удалось сохранить границы")
            return jsonify({"ok": False, "error": f"{type(e).__name__}: {e}"}), 500

    @web.route("/api/miniapp/army", methods=["POST"])
    def miniapp_army():
        payload = request.get_json(silent=True) or {}
        uid, err = user_id_from_request(payload)
        if err:
            return jsonify({"ok": False, "error": err}), 400
        try:
            return save_current(_save_army, uid, payload)
        except Exception as e:
            log.exception("Мини-приложение: не удалось сохранить расположение дивизий")
            return jsonify({"ok": False, "error": f"{type(e).__name__}: {e}"}), 500

    @web.route("/api/miniapp/presence", methods=["POST"])
    def miniapp_presence():
        payload = request.get_json(silent=True) or {}
        uid, err = user_id_from_request(payload)
        if err:
            return jsonify({"ok": False, "error": err}), 400
        try:
            return jsonify(_save_presence(uid, payload))
        except Exception as e:
            log.exception("Мини-приложение: не удалось сохранить присутствие игрока")
            return jsonify({"ok": False, "error": f"{type(e).__name__}: {e}"}), 500

    @web.route("/api/miniapp/ask", methods=["POST"])
    def miniapp_ask():
        payload = request.get_json(silent=True) or {}
        uid, err = user_id_from_request(payload)
        if err:
            return jsonify({"ok": False, "error": err}), 400
        try:
            return jsonify(_run(_create_ask(uid, payload)))
        except Exception as e:
            log.exception("Мини-приложение: не удалось создать запрос к игроку")
            return jsonify({"ok": False, "error": f"{type(e).__name__}: {e}"}), 500

    @web.route("/api/miniapp/agreement", methods=["POST"])
    def miniapp_agreement():
        import agreements
        payload = request.get_json(silent=True) or {}
        uid, err = user_id_from_request(payload)
        if err:
            return jsonify(ok=False,error=err),400
        try:
            target = payload.get("to")
            strength = None
            if payload.get("op") in ("demand","autonomy") and not players_map().get(target):
                snapshot = _run(build_state(uid))
                strength = agreements.strength(snapshot["countries"], _player_iso(uid), target)
            import treaties
            vote = _run(treaties.map_review(uid,payload))
            item = agreements.submit(uid,payload,strength,vote=vote)
            if _BOT and item["status"]=="pending":
                try:
                    _run(agreements.notify(_BOT, item))
                except Exception:
                    log.warning("Договор сохранён, но отправка уведомления не завершилась")
            return jsonify(ok=True,item=item)
        except (ValueError,TypeError) as exc:
            return jsonify(ok=False,error=str(exc)),400

    # статика сайта: файлы остаются в своей папке, но раздаются тем же сервером, что и бот
    if os.path.isdir(MINIAPP_DIR):
        @web.route("/miniapp/")
        @web.route("/miniapp/<path:sub>")
        def miniapp_static(sub=""):
            if not sub:
                return send_from_directory(MINIAPP_DIR, "index.html")
            return send_from_directory(MINIAPP_DIR, sub)
    else:
        log.info("Папка мини-приложения не найдена (%s) — /miniapp/ раздавать не буду", MINIAPP_DIR)
    return web
