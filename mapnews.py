"""Campaign events and persistent Telegram delivery. The caller owns the game transaction."""
import asyncio
import html
import json
import logging

import database as db
from rptime import get_rp_datetime
from worldbank import ISO_RU

QUEUE = "map_news_queue"
log = logging.getLogger(__name__)


def record(kind, iso, title, body):
    year = get_rp_datetime().get("year")
    text = title + "\n" + body
    ident = db.add_world_event(kind, iso, 2, text, year)
    if db.get_setting("world_chat_id") in (None, "", "0", 0):
        return
    queue = json.loads(db.get_setting(QUEUE) or "[]")
    queue.append([ident, kind, title, body])
    db.set_setting(QUEUE, json.dumps(queue, ensure_ascii=False))


def changes(before, after, wars, players):
    """Report only the net change per province in a committed server turn."""
    import agreements
    if before == after:
        return
    owners = agreements.owners()
    pairs = {frozenset(pair) for pair in wars if set(pair).intersection(players)}
    groups = {}
    for pid in sorted(set(before) | set(after)):
        owner = owners.get(pid)
        old, new = before.get(pid, owner), after.get(pid, owner)
        if not owner or old == new or frozenset((old, new)) not in pairs:
            continue
        groups.setdefault((new, old, new == owner), []).append(pid)
    if not groups:
        return
    names = agreements.area_names()
    lines = []
    for (new, old, freed), pids in groups.items():
        verb = "возвращает под свой контроль" if freed else "берёт под контроль"
        areas = ", ".join(names.get(pid, pid) for pid in pids[:5])
        if len(pids) > 5:
            areas += f" и ещё {len(pids)-5}"
        lines.append(f"{ISO_RU.get(new,new)} {verb} территории в боях со стороной {ISO_RU.get(old,old)}. Области — {areas}.")
    record("war", next(iter(groups))[0], "Сводка с фронта", "\n".join(lines))


def _ack(ids):
    with db.tx():
        queue = json.loads(db.get_setting(QUEUE) or "[]")
        db.set_setting(QUEUE, json.dumps([x for x in queue if x[0] not in ids], ensure_ascii=False))


async def flush(bot):
    from events import publish
    queue = json.loads(db.get_setting(QUEUE) or "[]")
    if not queue:
        return True
    ids, lines = [], []
    for ident, kind, title, body in queue[:5]:
        line = "🗺 <b>" + html.escape(title) + "</b>\n" + html.escape(body[:3000])
        if lines and sum(map(len, lines)) + len(line) > 3600:
            break
        ids.append(ident)
        lines.append(line)
    if not await publish(bot, "\n\n".join(lines), skip_market=True, run_hooks=False,
                         notify_kind="war" if any(q[1]=="war" for q in queue[:len(ids)]) else "world"):
        return False
    await db.arun(_ack, ids)
    return True


async def scheduler(bot):
    while True:
        try:
            ok = await flush(bot)
        except Exception:
            log.exception("Не удалось опубликовать новости с карты")
            ok = False
        await asyncio.sleep(5 if ok else 60)
