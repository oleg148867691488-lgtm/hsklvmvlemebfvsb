"""One persistent campaign, advanced by the bot even without open Telegram clients."""
import asyncio
import base64
import gzip
import json
import logging
import time
from contextlib import contextmanager
from datetime import date
from functools import lru_cache
from pathlib import Path

import agreements
import campaign
import mapnews
import mapwar
import database as db
from histcountries import country_records
import miniapp_api as api
import rptime
import world

log = logging.getLogger(__name__)
HERE = Path(__file__).parent
CLOCK = "simulation_clock"
SAVE = "simulation_world"
DAY = 86400000
BATCH = 14
WATCH = (campaign.KEY, campaign.SEEN, "alliances", "blocs", "campaign_rates", CLOCK, mapwar.KEY, api.CTRY_KEY, api.ARMY_KEY, api.TERR_KEY, agreements.KEY,
         "mycountry", "wars", "war_allies", "annexed", "vassals", "rp_year", "rp_anchor_date", "rp_start_year", "campaign_map_year", "campaign_preserved")


def clock():
    data = json.loads(db.get_setting(CLOCK) or "null")
    if not data:
        return data
    # The command can be issued between two daily ticks. A cached occupation
    # or battle must not bring a dissolved country back on the next poll.
    gone = world.annexed_map()
    active = {frozenset(pair) for pair in world.wars()}
    if data.get("control") and not gone:
        ceded = api._terr_all()
        data["control"] = {pid: ctrl for pid, ctrl in data["control"].items()
                           if pid not in ceded or frozenset((ctrl, ceded[pid])) in active}
    if gone or ("wars" in data and active != {frozenset(p) for p in data["wars"]}):
        for code in gone:
            data.get("npc", {}).pop(code, None)
        data["battles"] = [b for b in data.get("battles", [])
                           if b["atkOwner"] not in gone and b["defOwner"] not in gone
                           and frozenset((b["atkOwner"], b["defOwner"])) in active]
        owners = agreements.owners()
        data["control"] = {pid: ctrl for pid, ctrl in data.get("control", {}).items()
                           if ctrl not in gone and frozenset((ctrl, owners.get(pid))) in active}
    return data


def prepare_release(iso):
    """Discard old occupations before /unannex makes the country's saves visible again."""
    with api._save_lock:
        current = clock()
        if current:
            db.set_setting(CLOCK, encode(current))
        rec = country_records(api._army_all()).get(iso)
        if not rec or not rec.get("units"):
            return
        _, origins = agreements.map_changes(world.annexed_map())
        dmz = agreements.read()["dmz"]
        home = {pid for pid, code in origins.items() if code == iso and not dmz.get(pid)}
        if not home:
            return
        fallback = min(home)
        for unit in rec["units"]:
            if unit.get("p") not in home:
                unit["p"] = fallback
            if unit.get("m") not in home:
                for key in ("m", "progress", "air", "sea"):
                    unit.pop(key, None)
        rec["ts"] = time.time()
        api._update_map(api.ARMY_KEY, {iso: rec})


def stamp(rp):
    return (date(rp["year"], rp["month"], rp["day"]) - date(1970, 1, 1)).days * DAY


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


@lru_cache(maxsize=3)
def baseline_manpower(year):
    """Use exactly the scenario's existing divisions before its first server tick."""
    req = dict(year=year, steps=0, until=0, countries={}, armies={}, active={},
               wars=[], territory={}, subjects={}, dmz={}, campaign=True)
    return compute(req).get("manpower", {})


@contextmanager
def rules_engine():
    from py_mini_racer import MiniRacer
    with MiniRacer() as engine:
        engine.set_hard_memory_limit(192 * 1024**2)
        engine.eval("var window=globalThis, console={warn(){},log(){},error(){}};")
        engine.eval(gzip.decompress((HERE / "simulation_rules.js.gz").read_bytes()).decode())
        engine.eval((HERE / "simulation.js").read_text(encoding="utf8"))
        geometry = json.loads(gzip.decompress((HERE / "simulation_map.json.gz").read_bytes()))
        engine.call("(x=>{initGeometry(x);return true})", geometry)
        yield engine


def compute(request):
    with rules_engine() as engine:
        return engine.call("simulate", request, timeout_sec=35)


def rebellion_orders(state,players,steps,day,stability):
    import random
    orders={}
    rebels=state.get("rebels",{})
    if state.get("sovietUprising")=="pending" and not state.get("sovietTransition") and "RUS" not in campaign.frozen_states(state) and "RUS" not in world.annexed_map():
        orders["RUS"]=dict(code=f"REV_RUS_{day}",pick=random.random())
    for k in sorted(players):
        if k=="RUS" and state.get("sovietStage") and not state.get("sovietTransition"):
            continue
        level=stability.get(k,60)
        if level>=20 or campaign.protected(state,k) or k in campaign.frozen_states(state) or k in world.annexed_map():
            continue
        if any(v["parent"]==k and (day-v["day"]<60 or campaign.war(k,r)) for r,v in rebels.items()):
            continue
        # Independent daily checks, also when a single offline batch covers many days.
        if random.random() < 1-(1-(20-max(0,level))*.002)**steps:
            orders[k]=dict(code=f"REV_{k}_{day}",pick=random.random())
    return orders


def commit_revolts(state,out,meta):
    for k,x in out.get("revolts",{}).items():
        code,pid=x["code"],x["pid"]
        if k=="RUS" and state.get("sovietUprising")=="pending":
            state["sovietUprising"]=code
        api._update_map(api.TERR_KEY,{pid:code})
        state.setdefault("released",{})[code]=[pid]
        state.setdefault("rebels",{})[code]=dict(parent=k,day=out["day"])
        place=agreements.area_names()[pid]
        title="Повстанцы · "+place
        state.setdefault("identities",{})[code]=dict(name=title,capital=pid,capitalName=place,version=1)
        world.add_war(code,k)
        db.war_get_or_create(code,k)
        root=campaign.pair(code,k)
        state["wars"][root]=dict(a=code,b=k,root=root,ts=time.time())
        meta["wars"].append([code,k])
        text=f"{campaign.name(k)} теряет контроль над областью {place}. Повстанцы провозгласили своё государство и начали войну против правительства."
        campaign.notify(k,text)
        mapnews.record("war",k,"Мятеж в стране",text)
    if out.get("revolts"):
        campaign.write(campaign.KEY,state)


def commit_civil(state,out,meta):
    """Apply the borders, army split, government and war inside the same save transaction."""
    import focuses
    import society
    for k,x in out.get("coups",{}).items():
        job=state["civilOrders"].pop(k)
        progress=state["focuses"][k]
        progress.pop("active",None)
        if x.get("error"):
            campaign.notify(k,"Переворот отменён. "+x["error"])
            continue
        code,lands=x["code"],x["pids"]
        previous=dict(state.get("identities",{}).get(k,{}))
        previous.setdefault('name',campaign.name(k))
        fields=society.profile_fields(k)
        before={key:fields.get(key,"") for key in ("ideology","president","pm","vice_president")}
        state.setdefault("civilWars",{})[k]=dict(code=code,prior=previous,fields=before,
                                                 ideology=x["ideology"],key=job["key"])
        state.setdefault("released",{})[code]=lands
        state.setdefault("rebels",{})[code]=dict(parent=k,day=out["day"],civil=True)
        state.setdefault("identities",{})[code]=dict(name=job["name"],capital=lands[0],version=1,
                                                       ideology=x["ideology"])
        api._update_map(api.TERR_KEY,dict.fromkeys(lands,code))
        world.add_war(code,k)
        db.war_get_or_create(code,k)
        root=campaign.pair(code,k)
        state["wars"][root]=dict(a=code,b=k,root=root,ts=time.time(),civil=True)
        meta["wars"].append([code,k])
        focuses.apply_regime(state,k,job["key"],job["ideology"])
        progress.setdefault("titles",{})[job["key"]]=job["title"]
        progress.setdefault("done",[]).append(job["key"])
        text=(f'{campaign.name(k)}. {job["name"]} удерживают {len(lands)} обл. '
              f'За прежнюю власть — {x["count"]} див., за новое правительство — {x["remain"]}.')
        campaign.notify(k,"Гражданская война. "+text)
        mapnews.record("war",k,"Гражданская война · "+job["title"],text)
    for k,x in out.get("civilResults",{}).items():
        code=x["code"]
        civil=state["civilWars"].pop(k)
        world.end_war(code,k)
        db.war_delete_pair(code,k)
        state["wars"].pop(campaign.pair(code,k),None)
        meta["wars"]=[w for w in meta["wars"] if set(w)!={code,k}]
        api._update_map(api.TERR_KEY,dict.fromkeys(x["pids"],k))
        state["released"].pop(code,None)
        state["identities"].pop(code,None)
        campaign.write("annexed",{**world.direct_annexations(),code:k})
        result="Новое правительство победило."
        if not x["won"]:
            result="Прежняя власть вернулась."
            prior=civil["prior"]
            prior["ideology"]=civil["ideology"]
            prior["version"]=state["identities"][k].get("version",0)+1
            state["identities"][k]=prior
            for field,value in civil["fields"].items():
                society.set_profile_field(k,field,value)
            progress=state["focuses"][k]
            progress["done"].remove(civil["key"])
            progress["failed"]=civil["key"]
        text=campaign.name(k)+". "+result+" Страна объединена."
        campaign.notify(k,text)
        mapnews.record("peace",k,"Гражданская война завершена",text)
    campaign.write(campaign.KEY,state)


def advance():
    return _advance(False)


def _advance(locked):
    rp = rptime.get_rp_datetime()
    if not rp.get("year"):
        return False
    now = stamp(rp)
    with api._save_lock:
        current = clock()
        state=campaign.read()
        pending=state.get("civilOrders",{})
        if not current:
            current = dict(until=now, revision=1, day=0, control={})
            db.set_setting(CLOCK, encode(current))
            if not pending:
                return False
        if current["until"] == now and not pending:
            return False
        if current["until"] > now:
            current.update(until=now, revision=current["revision"]+1)
            db.set_setting(CLOCK, encode(current))
            return False
        snapshot = [db.get_setting(key) for key in WATCH]
        players = api.players_map()
        # Positions and country data arrive independently. A march is valid even
        # on a first launch where the larger country save has not arrived yet.
        armies = api._army_all()
        positions = country_records(armies)
        records = country_records(api._ctry_all())
        queued = mapwar.pending()
        orders = {k:o for k,o in queued.items() if players.get(k)==o["uid"]}
        # Players who have never opened the map still get the scenario army.
        # Leave existing hand-made orders intact unless the player commands it.
        lands = None
        explicit=set(orders)
        for a,b in world.wars():
            if a not in players and b not in players:
                continue
            if lands is None:
                lands = set(agreements.owners().values())
            if a not in lands or b not in lands:
                continue
            for k,foe in ((a,b),(b,a)):
                if k in players and k not in positions and k not in records:
                    # Group existing scenario troops for Telegram without moving them during the grace period.
                    orders.setdefault(k,dict(mode="stop",foe=foe))
        steps=min(BATCH,(now-current["until"])//DAY)
        coups={}
        if now==current["until"]+steps*DAY:
            for k,job in pending.items():
                title=("Сторонники Гитлера" if job["title"]=="Свергнуть Гитлера"
                       else "Сторонники прежней власти · "+campaign.name(k))
                job["name"]=title
                coups[k]=dict(job,code=f'REV_{k}_{current["day"]}_{current["revision"]}')
        stability={x["country"]:x["stability"] for x in db.all_states() if x["country"] in players or x["country"] in state.get("focuses",{}) or x["country"] in state.get("revoltGrace",{})}
        rolls=rebellion_orders(state,players,steps,current.get("day",0),stability)
        if state.get("sovietUprising")=="pending" and "RUS" in rolls:
            import historical_maps
            rolls["RUS"]["allowed"]=[i for i,k in enumerate(historical_maps.scenario(1992)) if k=="RUS"]
        for k in pending:
            rolls.pop(k,None)
        requests=state.get("requests",[])
        transfers={x[side] for x in requests for side in ("to","source")}
        subjects=world._load("vassals", {})
        transfers.update(subjects)
        transfers.update(subjects.values())
        transfers.update(pending)
        countries = {}
        for iso in players:
            if iso not in positions and iso not in records and iso not in orders and iso not in transfers and iso not in rolls:
                continue
            record = records.get(iso) or {}
            record.setdefault("country", {})
            countries[iso] = record
            if iso in positions:
                armies[iso] = positions[iso]
        if not countries and not (subjects or players or world.wars() or pending or rolls):
            current.update(until=now, revision=current["revision"]+1)
            db.set_setting(CLOCK, encode(current))
            return False
        saved = db.get_setting(SAVE)
        until = current["until"] + steps*DAY
        annexed = world.annexed_map()
        territory, origins = agreements.map_changes(annexed)
        req = dict(year=int(db.get_setting("campaign_map_year") or db.get_setting("rp_start_year") or rp["year"]),
                   preserved=world._load("campaign_preserved",{}),
                   campaign=True, threats=[[x["a"],x["b"]] for x in state["claims"].values()], relations=campaign.relations(state),rolls=rolls,stability=stability,
                   coups=coups,civilWars={k:v["code"] for k,v in state.get("civilWars",{}).items()},
                   protected=[pid for x in state.get("autonomy",{}).values() for pid in x["areas"]],
                   auto={k:v for k,v in campaign.auto(state).items() if k in players and k not in explicit},
                   reinforcement=requests, frozen=sorted(campaign.frozen_states(state)), fronts=campaign.war_fronts(state),
                   countries=countries, armies=armies, active=players, orders=orders,
                   territory=territory, annexed=annexed, annexOrigins=origins,
                   wars=[(a,b) for a,b in world.wars() if a not in annexed and b not in annexed],
                   dmz=agreements.read()["dmz"],
                   subjects=subjects, autonomous=state.get("autonomy",{}), steps=steps, until=until)

    # No database lock during V8 computation. Retry if an order arrived meanwhile.
    req["previous"] = gzip.decompress(base64.b64decode(saved)).decode() if saved else None
    out = compute(req)
    packed = base64.b64encode(gzip.compress(out["previous"].encode(), compresslevel=3)).decode()
    with api._save_lock:
        if (snapshot != [db.get_setting(key) for key in WATCH] or
                any(db.get_state(k)["stability"]>=20 for k in out.get("revolts",{}))):
            # On a busy server reserve one turn for progress instead of starving the clock.
            if not locked:
                return _advance(True)
            return True
        rev = current["revision"]+1
        ts = time.time()
        all_countries = api._ctry_all()
        campaign.accrual(out["countries"], steps)
        for iso, units in out["positions"].items():
            rec = out["countries"][iso]
            rec.update(ts=ts, revision=rev)
            all_countries[iso] = rec
            armies.setdefault(iso, {}).update(ts=ts, units=units, revision=rev)
        issued = {}
        for a,b in req["wars"]:
            pair = "|".join(sorted((a,b)))
            times = [orders[k]["ts"] for k,foe in ((a,b),(b,a))
                     if orders.get(k, {}).get("foe") == foe and "ts" in orders[k]]
            if pair in current.get("issued", {}):
                issued[pair] = current["issued"][pair]
            if times:
                issued[pair] = min(times)
        meta = dict(issued=issued, until=until, day=out["day"], revision=rev, control=out["control"],
                    npc=out["npc"], service=out.get("service",{}), npcIndustry=out.get("npcIndustry",{}),
                    manpower=out.get("manpower",{}), fleets=out.get("fleets",{}), battles=out["battles"], wars=req["wars"])
        values = {SAVE: packed, api.CTRY_KEY: encode(all_countries),
                  api.ARMY_KEY: encode(armies), CLOCK: encode(meta)}
        if not saved:
            values["campaign_map_version"] = "4"
            values["campaign_map_year"] = str(req["year"])        # мир создан на границах этого года
        if queued:
            values[mapwar.KEY] = "{}"
        try:
            with db.tx():
                if requests or out.get("surrenders"):
                    for k,scores in out.get("surrenders",{}).items():
                        campaign.open_conference(state,k,scores,out["control"])
                    for x in requests:
                        n=out.get("transferred",{}).get(str(x["id"]),0)
                        mapnews.record("agreement",x["to"],"Передача войск",
                            f'{campaign.name(x["source"])} → {campaign.name(x["to"])}. Передано дивизий — {n} из {x["count"]}.')
                    state["requests"]=[]
                    campaign.write(campaign.KEY,state)
                mapnews.changes(current.get("control", {}), out["control"], req["wars"], players)
                for iso,counts in out.get("reports",{}).items():
                    lines=[text+(f" ×{n}" if n>1 else "") for text,n in counts.items()]
                    campaign.notify(iso,("Сводка с карты · "+campaign.name(iso)+"\n"+"\n".join(lines))[:3500])
                if out.get("revolts"):
                    commit_revolts(state,out,meta)
                    values[CLOCK]=encode(meta)
                if out.get("coups") or out.get("civilResults"):
                    commit_civil(state,out,meta)
                    values[CLOCK]=encode(meta)
                for key, value in values.items():
                    db.set_setting(key, value)
        except Exception:
            # set_setting updates the in-process cache before SQL commit.
            db.load_settings()
            raise
    return until < now


async def update_budget():
    """Use the bot economy even when nobody has opened the app recently."""
    import economy
    year=rptime.get_rp_datetime().get("year")
    if year and api.players_map():
        snapshot=await economy.snapshot(year)
        with api._save_lock:
            campaign.rates(snapshot.get("countries",{}))


async def scheduler():
    next_budget=0
    while True:
        if time.monotonic()>=next_budget:
            next_budget=time.monotonic()+240
            try:
                await asyncio.wait_for(update_budget(),timeout=15)
            except Exception:
                log.exception("Бюджет не обновлён. Используем последнюю ставку")
        try:                                             # границы мира идут за РП-годом: 1936 → … → 1990 → 1991
            import map_upgrade
            year = await asyncio.to_thread(map_upgrade.follow)
            if year:
                rp = rptime.get_rp_datetime()
                mapnews.record("news", "", "Границы мира", f"Наступил {year} год: границы пересчитаны "
                               f"по исторической карте {year} года. Захваты и войска игроков сохранены.")
                log.info("Границы мира пересчитаны на %s год (РП %s)", year, rp.get("year"))
        except Exception:
            log.exception("Не удалось пересчитать границы мира под новый РП-год")
        try:
            more = await asyncio.to_thread(advance)
        except Exception:
            log.exception("Не удалось рассчитать игровой день. Повторим с последней записи")
            more = False
        await asyncio.sleep(0.5 if more else 5)
