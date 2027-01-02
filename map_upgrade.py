"""One-time upgrade of existing campaigns to historical province ownership."""
import base64
import gzip
import json
from pathlib import Path

import historical_maps
import simulation as sim

VERSION = "4"
PINS = "campaign_preserved"
BACKUP = "campaign_before_map_v4"
MAPYEAR = "campaign_map_year"


def map_year() -> int:
    """Год, чьи исторические границы сейчас лежат в мире (0 — ещё не отмечен)."""
    raw = sim.db.get_setting(MAPYEAR) or sim.db.get_setting("rp_start_year") or 0
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def follow(year=None):
    """В советском сценарии дождаться раздела республик. ГДР сохраняется до договора.

    Дёшево, когда год не сменился: сценарии кэшированы, сравнение — одна сверка списков провинций.
    Возвращает год, на который перешли границы, или None."""
    db = sim.db
    y = int(year or sim.rptime.get_rp_datetime().get("year") or 0)
    # In a Soviet campaign the republics and the GDR change by treaty or event.
    if 1922 <= int(db.get_setting("rp_start_year") or 0) <= 1990 and map_year()<=1990 and y>=1991 and not sim.campaign.read().get("sovietTransition"):
        y=1990
    if not (1900 <= y <= 2026):
        return None
    if not (db.get_setting(sim.SAVE) or sim.api._ctry_all() or sim.api._army_all()):
        return None                                       # мира ещё нет — первый расчёт создаст его с нужного года
    cur = map_year()
    if not cur:
        db.set_setting(MAPYEAR, str(y))
        return None
    if y <= cur:
        return None
    if historical_maps.scenario(y) == historical_maps.scenario(cur):
        db.set_setting(MAPYEAR, str(y))                   # в этом году границы те же — просто отмечаем год
        return None
    changed = migrate(y)
    if not db.get_setting(MAPYEAR):
        db.set_setting(MAPYEAR, str(y))
    return y if changed is not None else None


def prior_map(year, version):
    data = historical_maps.source()
    if version not in ("2","3"):
        return data["maps"][data["years"][str(year)]]
    old = list(historical_maps.scenario(year))
    for n in range(3,int(version)-1,-1):
        with gzip.open(Path(__file__).with_name(f"borders_v{n}.json.gz"), "rt") as f:
            delta = json.load(f)[str(year)]
        for index, code in delta.items():
            old[int(index)] = code
    return old


def migrate(target_year=None):
    """Run after database initialization, before orders or the first simulation tick."""
    db, api = sim.db, sim.api
    with api._save_lock:
        version = db.get_setting("campaign_map_version")
        if version == VERSION and target_year is None:
            return
        saved = db.get_setting(sim.SAVE)
        records = sim.country_records(api._ctry_all())
        armies = sim.country_records(api._army_all())
        transfers = api._terr_all()
        if not (saved or records or armies or transfers):
            return
        s = json.loads(gzip.decompress(base64.b64decode(saved))) if saved else None
        year = int(db.get_setting(MAPYEAR) or db.get_setting("rp_start_year")
                   or (s or {}).get("eraId","").lstrip("y")
                   or sim.rptime.get_rp_datetime().get("year") or 1936)
        year = max(1900, min(year, 2026))
        ids = historical_maps.source()["ids"]
        old = list(historical_maps.scenario(year) if version == VERSION or (target_year is not None and not saved and not version)
               else prior_map(year, version))
        for i,k in sim.world._load(PINS,{}).items():
            old[int(i)] = k
        target = year if target_year is None else min(2026,max(1900,target_year))
        new = historical_maps.scenario(target)
        if s and len(s["provinces"]) != len(ids):
            raise ValueError("Размер сохранённой карты не совпадает с атласом")
        clock = json.loads(db.get_setting(sim.CLOCK) or "null")
        annexed = sim.world.annexed_map()
        conf = sim.campaign.read()["conferences"]
        locked = set(transfers) | set((clock or {}).get("control", {})) | set(sim.agreements.read()["dmz"])
        for c in conf.values():
            locked.update(c["lands"])
        for rec in armies.values():
            for unit in rec.get("units", []):
                locked.update((unit.get("p"), unit.get("m")))
        active = set(api.players_map()) | set(records) | set(armies)
        reserved = set()
        for country in [v.get("country", {}) for v in records.values()] + list((s or {}).get("countries", {}).values()):
            for key in ("construction", "training"):
                reserved.update(item.get("prov") for item in country.get(key, []) if isinstance(item, dict))
        if s:
            reserved.update(b["prov"] for b in s["battles"])
            for unit in s["divisions"].values():
                if unit["owner"] in active and not unit.get("dead") and (unit.get("clientId") or unit.get("move") or unit.get("battleId")):
                    reserved.add(unit["prov"])
                    reserved.update((unit.get("move") or {}).get("path", []))
        # Compare with an untouched copy of the ORIGINAL scenario. Every save
        # includes empty provinces and starting factories, even without construction.
        with sim.rules_engine() as engine:
            baseline = engine.call("""(([year,owners])=>{
              Bot.state={rp:{preserved:Object.fromEntries(owners.map((k,i)=>[i,k]))}};
              const base=Game.createState('y'+year,'USA');
              Mil.restorePorts(base);
              return base.provinces.map(p=>p.buildings)
            })""", [year,old])
            pins = {int(i):code for i,code in sim.world._load(PINS,{}).items()}
            if target_year is not None and target>=1991 and year<=1990 and sim.campaign.read().get("sovietTransition") and "DDR" not in annexed:
                for i,k in enumerate(old):
                    if k=="DDR":
                        pins[i]=k
            changed = {}
            for i, pid in enumerate(ids):
                if i in pins:
                    continue
                origin = old[i]
                p = s["provinces"][i] if s else {}
                owner = p.get("owner", origin)
                if owner != origin and origin not in annexed and pid not in transfers:
                    # Some very old saves hold conquests only in the world.
                    pins[i] = owner
                    continue
                if origin == new[i]:
                    continue
                rec = records.get(origin,{})
                placed = rec.get("buildings",{}).get(pid,{})
                def built(buildings):
                    return any(v and v > baseline[i].get(k,0) for k,v in buildings.items() if isinstance(v,(int,float)))
                if (pid in locked or i in reserved or origin in annexed or new[i] in annexed
                        or p.get("controller",owner)!=owner or p.get("dmz") or p.get("seaOrder")
                        or (origin in active and (p.get("ships") or p.get("planes"))) or built(placed)
                        or (origin in active and built(p.get("buildings",{})))):
                    pins[i] = origin
                else:
                    changed[i] = new[i]
            # Do not erase the last home province of a player, belligerent or subject.
            vital = active | set(sim.world._load("vassals",{})) | {k for pair in sim.world.wars() for k in pair}
            remaining = {pins.get(i,k) for i,k in enumerate(new)}
            for code in vital - remaining:
                for i in list(changed):
                    if old[i] == code:
                        pins[i] = code
                        del changed[i]
            if s:
                templates = engine.call("""(([year,preserved])=>{
                    Bot.state={rp:{preserved}};
                    return Game.createState('y'+year,'USA').countries
                })""", [target,pins])
                s["eraId"] = f"y{target}"
                for i,to in changed.items():
                    s["provinces"][i].update(owner=to, controller=to)
                for code,template in templates.items():
                    if code not in s["countries"]:
                        s["countries"][code] = template
                    country = s["countries"][code]
                    if country.get("capital") in changed and changed[country["capital"]] != code:
                        country.update(capital=template["capital"],capitalName=template["capitalName"])
                s["provIndex"] = {k:[] for k in s["countries"]}
                for i,p in enumerate(s["provinces"]):
                    s["provIndex"].setdefault(p["controller"],[]).append(i)
                for k,c in s["countries"].items():
                    if target_year is not None and s["provIndex"][k] and k not in annexed:
                        c["dead"] = False
                    if k not in templates and not s["provIndex"][k] and k not in vital:
                        c["dead"] = True
                if target_year is not None:
                    for uid,unit in list(s["divisions"].items()):
                        k=unit["owner"]
                        if k in active or unit["prov"] not in changed or unit.get("battleId"):
                            continue
                        home=s["provIndex"].get(k,[])
                        if home:
                            unit.update(prov=home[0],move=None,landing=None,state="idle",seaZone=None)
                        else:
                            del s["divisions"][uid]
        keys = (sim.SAVE, sim.CLOCK, "campaign_map_version", PINS, MAPYEAR, "rp_start_year", "rp_year", "rp_anchor_date")
        backup = {k:db.get_setting(k) for k in keys}
        try:
            with db.tx():
                db.set_setting(BACKUP if target_year is None else "campaign_before_year_change", sim.encode(backup))
                db.set_setting(PINS,sim.encode(pins))
                if not db.get_setting("rp_start_year"):
                    db.set_setting("rp_start_year",str(year))
                if s:
                    packed = gzip.compress(sim.encode(s).encode(),compresslevel=3)
                    db.set_setting(sim.SAVE,base64.b64encode(packed).decode())
                if clock:
                    clock["revision"] += 1
                    db.set_setting(sim.CLOCK,sim.encode(clock))
                db.set_setting("campaign_map_version",VERSION)
                db.set_setting(MAPYEAR,str(target))       # мир теперь на границах этого года
        except Exception:
            db.load_settings()
            raise
        sim.log.info("Обновлены границы %s года. Изменено %s областей, сохранено исключений %s",target,len(changed),len(pins))
        return len(changed)
