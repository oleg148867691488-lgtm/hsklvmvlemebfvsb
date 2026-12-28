"""
MINIAPP_API.PY — HTTP-мост между ботом и Telegram Mini App (папка «telegram miniapp»).

Мини-приложение — это карта и интерфейс, а данные мира (страна игрока, ВВП, бюджет,
население, армия, войны, союзы, аннексии, новости, стройка) берёт из бота — источника
правды. Файлы сайта остаются в своей папке (рядом с RPBOT), Flask отдаёт её как статику
по /miniapp/ — так сайт и бот живут вместе, но не перемешиваются.

Маршруты:
  POST /api/miniapp/auth    {initData}         → {ok, user_id, country, year}
  POST /api/miniapp/state   {initData|user_id} → снимок мира для мини-приложения
  GET  /api/miniapp/state?user_id=...          → то же (для отладки/локального запуска)
  GET  /miniapp/<path>                          → статика мини-приложения (index.html и т.д.)

Проверка initData — по алгоритму Telegram (HMAC-SHA256 от токена бота), поэтому подменить
страну на клиенте нельзя: сервер сам отдаёт страну игрока из базы бота (/mycountry).
"""
import asyncio
import hashlib
import hmac
import logging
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
    При user_id добавляется u=<id>&sig=<подпись> — иначе Telegram по URL-кнопке не даёт initData.
    """
    base = (getattr(C, "MINIAPP_URL", "") or "").strip()
    if not base:
        return ""
    parts = []
    origin = _self_origin()
    if origin and "api=" not in base:
        parts.append("api=" + urllib.parse.quote(origin, safe=""))
    if user_id is not None:
        try:
            uid = int(user_id)
        except (TypeError, ValueError):
            uid = None
        if uid:
            parts.append(f"u={uid}")
            parts.append("sig=" + sign_user(uid))
    if parts:
        base += ("&" if "?" in base else "?") + "&".join(parts)
    return base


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
    if max_age and data.get("auth_date"):
        try:
            if time.time() - float(data["auth_date"]) > max_age:
                return None
        except (TypeError, ValueError):
            pass
    try:
        data["user"] = json.loads(data.get("user") or "{}")
    except ValueError:
        data["user"] = {}
    return data


def user_id_from_request(payload: dict):
    """(user_id, ошибка). Приоритет: initData (Telegram) → подписанный user_id+sig (ссылка бота)
    → user_id без подписи (только локальная отладка, MINIAPP_ALLOW_DEV)."""
    p = payload or {}
    init_data = p.get("initData")
    if init_data:
        data = verify_init_data(str(init_data))
        if not data:
            return None, "initData не прошёл проверку подписи"
        uid = (data.get("user") or {}).get("id")
        return (int(uid), None) if uid else (None, "в initData нет user.id")
    if p.get("sig"):
        if verify_user_sig(p.get("user_id"), p.get("sig")):
            return int(p["user_id"]), None
        return None, "неверная подпись ссылки (sig)"
    raw = p.get("user_id")
    dev_ok = os.environ.get("MINIAPP_ALLOW_DEV", "1").strip().lower() not in ("0", "off", "false", "no")
    if raw and dev_ok and str(raw).lstrip("-").isdigit():
        return int(raw), None
    return None, "нужен initData (Telegram), подписанная ссылка бота или user_id (отладка)"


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
    from worldbank import ISO_RU

    rp = get_rp_datetime()
    year = int(rp.get("year") or economy.current_year())
    snap = await economy.snapshot(year)
    tension = world.tension()

    countries = {}
    for iso, row in (snap.get("countries") or {}).items():
        countries[iso] = {
            "name": ISO_RU.get(iso, iso),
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

    wars = [[str(a), str(b)] for a, b in world.wars()]
    annexed = {str(k): str(v) for k, v in (world.annexed_map() or {}).items() if k and v}

    allies = {}
    try:
        import aiwars
        for iso in countries:
            try:
                al = sorted(x for x in aiwars.allies_of(iso) if x != iso)
            except Exception:
                al = []
            if al:
                allies[iso] = al
    except Exception:
        log.debug("Не удалось собрать союзы для мини-приложения", exc_info=True)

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

    player = world.mycountry(user_id) if user_id else None
    return {
        "ok": True, "ts": time.time(),
        "rp": {"year": rp.get("year"), "month": rp.get("month"), "day": rp.get("day"),
               "hour": rp.get("hour"), "full": rp.get("full"),
               "days_to_new_year": rp.get("days_to_new_year")},
        "user": {"id": user_id, "country": player or None},
        "countries": countries, "wars": wars, "allies": allies, "annexed": annexed,
        "news": news, "constructions": constructions,
        "source": {"anchor": int(snap.get("anchor") or 0), "base_year": int(snap.get("base_year") or 0),
                   "real_year": int(snap.get("real_year") or 0)},
    }


# ---------------------------------------------------------------- Flask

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
        return _state_resp(uid)

    @web.route("/api/miniapp/state", methods=["GET"])
    def miniapp_state_get():
        uid, err = user_id_from_request({"user_id": request.args.get("user_id"),
                                         "sig": request.args.get("sig")})
        if err:
            return jsonify({"ok": False, "error": err}), 400
        return _state_resp(uid)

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
