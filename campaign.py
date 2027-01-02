"""Server-owned campaign decisions shared by Telegram, the map and daily turns."""
import asyncio
import html
import json
import logging
import math
import time
from datetime import datetime, timedelta

import agreements
import database as db
import mapnews
import miniapp_api as api
import rptime
import world
from worldbank import ISO_RU

KEY = "campaign_state"
CONFERENCE_SECONDS = 48 * 3600
SEEN = "campaign_seen"
OUTBOX = "campaign_notices"
KINDS = {"union":"Объединение", "alliance":"Союз", "passage":"Право прохода", "dock":"Заход в порты", "pact":"Пакт о ненападении",
         "guarantee":"Гарантия защиты", "arms":"Продажа вооружения",
         "lend":"Ленд-лиз", "autonomy":"Вхождение с автономией", "division":"Передача дивизий"}
EQUIP = {"weapon":"оружие","truck":"грузовики","tank":"танки","aircraft":"самолёты","armored":"бронетехника"}
# «Вхождение с автономией» — отказ от независимости целиком, а не уступка области: на такое
# соглашается только маленькая страна без защитников и под прямой военной угрозой.
AUTONOMY_POWERS = {"RUS","USA","CHN","GBR","FRA","DEU","ITA","JPN","IND","TUR","BRA"}
AUTONOMY_MAX_POP = 8_000_000        # больше — правительство не подпишет отказ от независимости
AUTONOMY_MAX_ARMY = 40_000          # своя армия: страна с дивизиями будет воевать
AUTONOMY_RATIO = 25                 # превосходство армии нападающего над армией страны
AUTONOMY_RATIO_WAR = 15             # страна уже воюет — держится хуже
log = logging.getLogger(__name__)


def name(k):
    from histcountries import campaign_name
    return campaign_name(k,int(rptime.get_rp_datetime().get("year") or db.get_setting("rp_start_year") or 1936))


def read():
    data = world._load(KEY,{})
    for k in ("claims","wars","treaties","conferences","effects"):
        data.setdefault(k,{})
    for c in data["conferences"].values():
        if "opened" not in c:  # Upgrade the old 30-minute conference only once.
            c["opened"]=c["ends"]-1800
            c["ends"]=c["opened"]+CONFERENCE_SECONDS
            c["version"]+=1
    return data


def write(key, data):
    db.set_setting(key,json.dumps(data,ensure_ascii=False,allow_nan=False))


def pair(a,b):
    return "|".join(sorted((a,b)))


def war(a,b):
    return any({a,b}==set(w) for w in world.wars())


def now_rp():
    p = rptime.get_rp_datetime()
    if not p.get("year"):
        raise ValueError("Сначала задайте год РП")
    return datetime(p["year"],p.get("month",1),p.get("day",1),p.get("hour",0),p.get("minute",0))


def justification_days(ideology, tension, discount=0):
    text=ideology.lower()
    t=min(100,max(0,tension))/100
    if any(v in text for v in ("нацизм","национал-социал","фаши","fascis","nazism")):
        days=180-120*t
    elif "демократ" in text or "democ" in text:
        days=547.5*(1-t)+120*t
    else:
        days=210-180*t
    return max(0,days-discount)


def deadline(now,days):
    """Two real hours per calendar month, with an independent real-time floor."""
    import calendar
    real=rptime.now_msk()
    midnight=real.replace(hour=0,minute=0,second=0,microsecond=0)
    end=now+timedelta(days=days)
    fraction=(end.day-1+(end.hour+end.minute/60)/24)/calendar.monthrange(end.year,end.month)[1]
    expected=midnight+timedelta(days=end.year-now.year,hours=2*(end.month-1+fraction))
    minimum=real+timedelta(hours=8)
    if expected<minimum:
        year=now.year+(minimum.date()-real.date()).days
        month=1+minimum.hour//2
        elapsed=(minimum.hour%2)*3600+minimum.minute*60+minimum.second
        end=datetime(year,month,1)+timedelta(days=calendar.monthrange(year,month)[1]*elapsed/7200)
    label=max(expected,minimum)
    if label.second or label.microsecond:
        label+=timedelta(minutes=1)
    return dict(end=end.isoformat(timespec="minutes"),earliest=minimum.timestamp(),
                label=f"{end:%d.%m.%Y %H:%M} РП ({label:%d.%m %H:%M} МСК)")


def ready(claim,now):
    return now>=claim["end"] and rptime.now_msk().timestamp()>=claim.get("earliest",0)


def politics(iso):
    import society
    record = (api._ctry_all().get(iso) or {}).get("country",{})
    ideology = society.profile_fields(iso).get("ideology") or record.get("ideology") or ""
    return str(ideology), world.tension().get(iso,0)


def notify(iso, text):
    uid = api.players_map().get(iso)
    if uid:
        pending = world._load(OUTBOX,[])
        pending.append([uid,iso,text])
        write(OUTBOX,pending)


def touch(uid):
    if not uid:
        return
    with api._save_lock:
        iso=api._player_iso(uid)
        if not iso:
            return
        seen=world._load(SEEN,{})
        now=time.time()
        if now-seen.get(iso,0)>=15:
            seen[iso]=now
            write(SEEN,seen)


async def activity(update,context):
    if update.effective_user and not update.effective_user.is_bot:
        await asyncio.to_thread(touch, update.effective_user.id)


def alliances():
    import aiwars, blocs
    gone=world.annexed_map()
    links={}
    def connect(a,b):
        if a!=b and a not in gone and b not in gone:
            links.setdefault(a,set()).add(b)
            links.setdefault(b,set()).add(a)
    for a,b in aiwars.alliances():
        connect(a,b)
    for group in blocs.all_blocs().values():
        if not blocs.is_active(group):
            continue
        members=group.get("members",[])
        for a in members:
            for b in members:
                connect(a,b)
    return {k:sorted(v) for k,v in links.items()}


def relations(d):
    import guarantees
    t=d["treaties"]
    links={k:t.get(k,[]) for k in ("passage","dock","embargo","pact","guarantee")}
    links["guarantee"]=list(links["guarantee"])
    for a,b,_ in guarantees.list_given():
        if [a,b] not in links["guarantee"]:
            links["guarantee"].append([a,b])
    links["allies"]=alliances()
    links["botFocuses"]={k:dict(title=job["title"],end=job["end"],done=len(x.get("done",[])))
                         for k,x in d.get("focuses",{}).items() if (job:=x.get("active")) and job.get("bot")}
    links["focusBonuses"]=d["effects"].get("focus",{})
    links["released"]=d.get("released",{})
    links["identities"]=d.get("identities",{})
    links["goodwill"]=d["effects"].get("goodwill",{})
    links["subjects"]=world._load("vassals",{})
    return links


def available_states(d):
    """Only countries with at least one unoccupied home province can fight."""
    import simulation
    control=(simulation.clock() or {}).get("control",{})
    return {k for pid,k in agreements.owners().items() if control.get(pid,k)==k} - frozen_states(d) - set(world.annexed_map())


def claim_allowed(rel,x,available):
    a,b=x["a"],x["b"]
    return (a in available and b in available and not war(a,b)
            and a not in rel["subjects"] and rel["subjects"].get(b)!=a
            and b not in rel["allies"].get(a,[])
            and not any(set(p)=={a,b} for p in rel["pact"]))


def ready_notice(x):
    return f"Обоснование войны {name(x['a'])} → {name(x['b'])} готово. Нападение требует отдельного приказа."


def valid_war(d,a,b):
    if a in frozen_states(d) or b in frozen_states(d):
        raise ValueError("Дождитесь окончания мирной конференции")
    if not {a,b}<=available_states(d):
        raise ValueError("Участник капитулировал или больше не контролирует свою территорию")
    if war(a,b):
        raise ValueError("Война уже идёт")
    rel=relations(d)
    if a in rel["subjects"]:
        raise ValueError("Внешнюю политику ведёт сюзерен")
    if b in rel["allies"].get(a,[]) or rel["subjects"].get(b)==a:
        raise ValueError("Сначала разорвите союз или зависимость")
    if any(set(p)=={a,b} for p in rel["pact"]):
        raise ValueError("Действует пакт о ненападении")


def justify(d,a,b,launch):
    valid_war(d,a,b)
    now=now_rp()
    ident=a+"|"+b
    prev=d["claims"].get(ident)
    if launch:
        if not prev or not ready(prev,now.isoformat()):
            raise ValueError("Оправдание войны ещё не готово")
        del d["claims"][ident]
        import wars
        tension=world.tension()
        for iso in (a,b):
            world.bump(tension,iso,15)
        wars._declare_persist(a,b,[],[],now.year,tension)
        msg=f"{name(a)} объявляет войну стране {name(b)}."
        mapnews.record("war",a,"Объявление войны",msg)
        notify(b,msg+" Откройте /app или напишите боту. Через 10 минут без активности включится оборона.")
        register(d,a,b)
        return msg
    if prev:
        raise ValueError("Оправдание уже начато")
    ideology,tension=politics(a)
    rejected=next((x for x in reversed(list(agreements.read()["items"].values()))
                   if x["kind"]=="demand" and x["status"]=="no" and x["a"]==a and x["b"]==b
                   and x.get("ts",0)>time.time()-86400),None)
    discount=min(30,10+5*len(rejected["areas"])) if rejected and not rejected.get("used") else 0
    if discount:
        deals=agreements.read()
        deals["items"][rejected["id"]]["used"]=True
        write(agreements.KEY,deals)
    timing=deadline(now,justification_days(ideology,tension,discount))
    label=timing["label"]
    d["claims"][ident]=dict(a=a,b=b,discount=discount,**timing)
    msg=f"{name(a)} готовит обоснование войны против страны {name(b)}. Срок — {label}."
    if discount:
        msg+=f" Учтён отказ на ультиматум (скидка до {discount} игровых дней)."
    mapnews.record("propaganda",a,"Обоснование войны",msg,other=b)
    notify(b,msg+" Можно подготовить фронт и договориться с союзниками.")
    return msg


def schedule_war(a,b,automatic=False):
    """Used by the old staff and AI entry points in player campaigns."""
    with api._save_lock,db.tx():
        d=read()
        key=a+"|"+b
        if key in d["claims"]:
            if automatic:
                return False,"Оправдание войны уже идёт"
            text=justify(d,a,b,True)
            started=True
        else:
            text=justify(d,a,b,False)
            d["claims"][key]["automatic"]=automatic
            started=False
        write(KEY,d)
        return started,text


def register(d,a,b):
    root=pair(a,b)
    if root in d["wars"]:
        return
    d["wars"][root]=dict(a=a,b=b,ts=time.time(),root=root)
    rel=relations(d)
    players=api.players_map()
    for side,foe in ((b,a),(a,b)):
        allies=set(rel["allies"].get(side,[]))
        if side==b:
            allies.update(k for k,target in rel["guarantee"] if target==side)
            if side in rel["subjects"]:
                allies.add(rel["subjects"][side])
        allies.update(k for k,master in rel["subjects"].items() if master==side)
        for k in sorted(allies-{side,foe}):
            if k in players and not war(k,foe):
                notify(k,f"{name(side)} участвует в войне со страной {name(foe)}. В /app → Дипломатия можно вступить или отказаться.")
            elif (side==b and ([k,side] in rel["guarantee"] or (b in players and not world.at_war(k))) or rel["subjects"].get(k)==side or
                  side==b and rel["subjects"].get(side)==k) and not war(k,foe) and k not in rel["allies"].get(foe,[]):
                try:
                    join(d,k,side,foe)
                except ValueError:
                    pass


def join(d,k,side,foe):
    rel=relations(d)
    if any(n in frozen_states(d) for n in (k,side,foe)):
        raise ValueError("Идёт мирная конференция")
    if not war(side,foe) or war(k,foe) or war(k,side) or k in (side,foe):
        raise ValueError("Состав войны изменился")
    if k in rel["allies"].get(foe,[]) or any(set(p)=={k,foe} for p in rel["pact"]):
        raise ValueError("С противником действует пакт или союз")
    if k not in rel["allies"].get(side,[]) and [k,side] not in rel["guarantee"] and rel["subjects"].get(side)!=k and rel["subjects"].get(k)!=side:
        raise ValueError("Нет союза или гарантии")
    origin=d["wars"].get(pair(side,foe),{})
    if [k,side] in rel["guarantee"] and k not in rel["allies"].get(side,[]) and origin.get("b")!=side:
        raise ValueError("Гарантии работают при нападении на защищаемую страну")
    attacker,defender=(foe,k) if origin.get("b")==side else (k,foe)
    world.add_war(attacker,defender)
    db.war_get_or_create(attacker,defender)
    d["wars"][pair(k,foe)]=dict(a=attacker,b=defender,root=origin.get("root",pair(side,foe)),ts=time.time())
    mapnews.record("war",k,"Вступление в войну",f"{name(k)} вступает в войну на стороне страны {name(side)} против страны {name(foe)}.")


def auto(d):
    seen=world._load(SEEN,{})
    result={}
    frozen=frozen_states(d)
    for w in d["wars"].values():
        k=w["b"]
        if k in frozen or w["a"] in frozen:
            continue
        if war(w["a"],k) and time.time()-max(w["ts"],seen.get(k,0))>=600:
            result.setdefault(k,[]).append(w["a"])
    return result

def terms(x,p):
    kind=x["kind"]
    if kind in ("arms","lend"):
        cat=p.get("equipment","weapon")
        qty=int(p.get("qty",0))
        price=int(p.get("price",0)) if kind=="arms" else 0
        if cat not in EQUIP or not 1<=qty<=1000000 or not (1 if kind=="arms" else 0)<=price<=1000000:
            raise ValueError("Проверьте количество и цену партии")
        x.update(equipment=cat,qty=qty,price=price)
        return f"{EQUIP[cat]} · {qty} ед. · {price} млн за партию"
    if kind=="division":
        qty=int(p.get("qty",1))
        if not 1<=qty<=50:
            raise ValueError("Можно запросить от 1 до 50 дивизий")
        x["qty"]=qty
        return f"Запрос {qty} дивизий у зависимой страны"
    if kind=="dock":
        return f"{name(x['a'])} просит доступ в порты страны {name(x['b'])}"
    if kind=="passage":
        return f"{name(x['a'])} просит проход через территорию страны {name(x['b'])}"
    if kind=="autonomy":
        return f"{name(x['b'])} входит в состав страны {name(x['a'])} с сохранением автономии"
    return KINDS[kind]


def stock(k,cat):
    return float(api._ctry_all().get(k,{}).get("country",{}).get("stockpile",{}).get(cat,0))


def validate(x, *, after_peace=False):
    if x["kind"]=="union":
        import focuses
        return focuses.check_union(x)
    a,b,k=x["a"],x["b"],x["kind"]
    rel=relations(read())
    if not after_peace and war(a,b):
        raise ValueError("Сначала заключите мир")
    if k=="alliance" and b in rel["allies"].get(a,[]):
        raise ValueError("Союз уже действует")
    if k=="division" and rel["subjects"].get(b)!=a:
        raise ValueError("Запрашивать дивизии можно только у своей марионетки")
    if k in ("alliance","pact","autonomy") and (a in rel["subjects"] or b in rel["subjects"]):
        raise ValueError("Зависимое государство не ведёт самостоятельную внешнюю политику")
    if k=="autonomy" and (world.at_war(b) or b in rel["subjects"].values()):
        raise ValueError("Сначала завершите войны и урегулируйте зависимые территории")
    if k=="autonomy" and b not in agreements.owners().values():
        raise ValueError("Нет областей для передачи")
    if [a,b] in rel.get(k,[]) or (k=="pact" and [b,a] in rel[k]):
        raise ValueError("Договор уже действует")
    if k in ("lend","arms"):
        if [a,b] in rel["embargo"] or [b,a] in rel["embargo"]:
            raise ValueError("Торговля запрещена эмбарго")
        if stock(a,x["equipment"])<x["qty"]:
            raise ValueError("На складе недостаточно снаряжения")
        if b not in api.players_map():
            raise ValueError("Для поставки выберите игрока")


def autonomy_refusal(a, b, power, rel):
    """Почему страна НЕ отдаст независимость по требованию (None — согласится).
    Раньше соглашались почти все, кто меньше 60 млн человек и 500 тыс. солдат: Чехословакия,
    Нидерланды, Дания, Швейцария «входили в состав» по щелчку. Вхождение с автономией — это
    смена суверенитета целиком, поэтому условия жёстче, чем у уступки пограничных областей."""
    if not power or None in power[:2]:
        return "Правительство сохраняет суверенитет."
    attack, defence = max(0.0, power[0] or 0), max(0.0, power[1] or 0)
    population = power[2] if len(power) > 2 else 0
    if b in AUTONOMY_POWERS or population >= AUTONOMY_MAX_POP or defence >= AUTONOMY_MAX_ARMY:
        return "Правительство сохраняет суверенитет."
    ideology = politics(b)[0].lower()
    if "демократ" in ideology or "парламент" in ideology:
        return "Правительство не подпишет отказ от независимости: этого не позволит парламент."
    if world._load("vassals", {}).get(b):
        return "Страна уже зависит от другой державы — решает её сюзерен."
    if b in rel["allies"].get(a, []):
        return "Союзник не входит в состав другой страны по требованию."
    if [x for x in rel["allies"].get(b, []) if x != a] or any(b in g and a not in g for g in rel["guarantee"]):
        return "Правительство опирается на союзников и не отдаёт независимость."
    need = AUTONOMY_RATIO_WAR if world.at_war(b) else AUTONOMY_RATIO
    if attack < max(20_000, need * max(1.0, defence)):
        return "Военная угроза недостаточна, чтобы отказаться от независимости."
    return None


def diplomatic_context(a,b):
    d=read()
    rel=relations(d)
    tension=world.tension()
    wars=world.wars()
    sides={}
    for k in (a,b):
        sides[k]=dict(allies=sorted(rel["allies"].get(k,[])),
            enemies=sorted(y if x==k else x for x,y in wars if k in (x,y)),
            preparingWarAgainst=sorted(c["b"] for c in d["claims"].values() if c["a"]==k),
            threatenedBy=sorted(c["a"] for c in d["claims"].values() if c["b"]==k),
            tension=tension.get(k,0))
    return dict(sender=a,recipient=b,sides=sides,worldWars=len(wars),
                relations=rel["goodwill"].get(pair(a,b),0),
                treaties={k:sorted(p for p in rel[k] if set(p)=={a,b})
                          for k in ("passage","dock","embargo","guarantee","pact")})


def pact_risk(ctx):
    a,b=ctx["sender"],ctx["recipient"]
    sender,recipient=ctx["sides"][a],ctx["sides"][b]
    if a in recipient["preparingWarAgainst"]:
        return "Правительство готовится к войне и не готово связывать себя пактом."
    if set(sender["enemies"]) & set(recipient["allies"]):
        return "Пакт помешает поддержать союзника, который уже воюет с инициатором."
    pressure=bool(set(recipient["enemies"]+recipient["threatenedBy"])-{a})
    if not pressure and ctx["relations"]<25 and (ctx["treaties"]["embargo"] or b in sender["preparingWarAgainst"]):
        return "Из-за эмбарго или подготовки войны правительство не доверяет предложению."


def answer(x,power):
    a,b,k=x["a"],x["b"],x["kind"]
    if world._load("vassals",{}).get(b)==a and k!="peace":
        return None
    if k=="request_land":
        # A peaceful request carries no threat and never counts as an ultimatum.
        homeland=agreements._base_owners({})
        land=sum(v==b for v in agreements.owners().values())
        if (world.at_war(b) or len(x["areas"])*5>land or
                b not in relations(read())["allies"].get(a,[]) or
                any(homeland.get(pid)!=a for pid in x["areas"])):
            return "Правительство не видит оснований для добровольной передачи."
        return None
    if k=="peace":
        import simulation
        control=(simulation.clock() or {}).get("control",{})
        if x["puppet"] or x["dmz"] or any(owner==b and control.get(pid)!=a for pid,owner in x["areas"].items()):
            return "Для уступок нужны фактический контроль и согласие правительства."
        owners=agreements.owners()
        if any(ctrl==b and owners.get(pid)==a for pid,ctrl in control.items()) and a not in x["areas"].values():
            return "Противник удерживает позиции и требует уступок."
        return None
    if k in ("demand","autonomy") and (not power or None in power[:2]):
        return "Правительство отклонило требование. Подтверждённой военной угрозы нет."
    if k=="demand":
        return agreements.refusal(agreements.read(),x,power)
    rel=relations(read())
    owners=agreements.owners()
    shared=any(owners.get(q)==a for pid,owner in owners.items() if owner==b
               for q in agreements._strategic_map()[pid][1])
    common=any(war(a,k2) and war(b,k2) for k2 in set(sum((list(w) for w in world.wars()),[])))
    ally=b in rel["allies"].get(a,[])
    if k=="autonomy":
        if not shared:
            return "Страны не имеют общей границы — вхождение в состав невозможно."
        reason=autonomy_refusal(a,b,power,rel)
        if reason:
            return reason
    elif k in ("passage","dock") and not (ally or common or [a,b] in rel["guarantee"] and shared):
        return "Нет союза или общего фронта для прохода войск."
    elif k=="alliance" and not (common or (shared and [a,b] in rel["guarantee"])):
        return "Нет общего противника или гарантий защиты соседу."
    elif k=="pact":
        return pact_risk(diplomatic_context(a,b))
    return None


def invalidate():
    import simulation
    clock=simulation.clock()
    if clock:
        clock["revision"]+=1
        write(simulation.CLOCK,clock)


def repair_autonomy():
    """Старые сделки «вхождение с автономией» отдавали области сюзерену целиком — получалась аннексия.
    Возвращаем автономии её области (вассалитет остаётся), чтобы автономия была автономией.
    Вызывается при запуске; повторно ничего не меняет. Возвращает число возвращённых областей."""
    d=read()
    owners=agreements.owners()
    back={}
    for v,rec in (d.get("autonomy") or {}).items():
        for pid in rec.get("areas") or []:
            if owners.get(pid)==rec.get("master"):
                back[pid]=v
    if not back:
        return 0
    api._handover(back)
    invalidate()
    log.info("Автономиям возвращены их области: %s обл.",len(back))
    return len(back)


def ratify(data,x):
    if x["kind"]=="union":
        import focuses
        return focuses.ratify(x)
    import aiwars
    d=read()
    a,b,k=x["a"],x["b"],x["kind"]
    if k=="alliance":
        if not aiwars.add_alliance(a,b):
            raise ValueError("Союз уже существует")
    elif k in ("pact","passage","dock","guarantee"):
        d["treaties"].setdefault(k,[]).append([a,b])
    elif k=="autonomy":
        # Автономия — не аннексия: области остаются за страной (свой цвет на карте, правительство и армия),
        # она становится вассалом с внутренним самоуправлением. Сюзерен получает её подкрепления и долю
        # промышленности автономии, а присоединить её полностью можно потом — действием «Присоединить»
        # (integrate). Старые записи, где области уже были переданы сюзерену, тоже поддерживаются.
        areas=[pid for pid,owner in agreements.owners().items() if owner==b]
        aiwars.set_vassal(b,a)
        d.setdefault("autonomy",{})[b]=dict(master=a,areas=areas)
    elif k=="division":
        d.setdefault("requests",[]).append(dict(source=b,to=a,count=x["qty"],id=x["id"]))
    elif k in ("arms","lend"):
        if x["price"]:
            agreements.transfer(data,b,a,x["price"]/1000)
        records=api._ctry_all()
        for code,delta in ((a,-x["qty"]),(b,x["qty"])):
            rec=records.get(code,{})
            if "stockpile" not in rec.get("country",{}):
                raise ValueError("Оба игрока должны сначала открыть карту")
            pile=rec["country"]["stockpile"]
            pile[x["equipment"]]=pile.get(x["equipment"],0)+delta
            rec["ts"]=time.time()
        write(api.CTRY_KEY,records)
        invalidate()
    write(KEY,d)


def conference_blocks(a,b,d=None):
    """A separate peace cannot also close a frozen war started by that pair."""
    d = read() if d is None else d
    frozen = frozen_states(d)
    if not frozen:
        return False
    root = pair(a,b)
    return a in frozen or b in frozen or any(
        w.get("root") == root and (w["a"] in frozen or w["b"] in frozen)
        for w in d["wars"].values()
    )


def end_conflict(a,b):
    # A separate peace releases a participant. Peace between the original
    # belligerents also ends the wars opened by their calls to arms.
    d=read()
    if conference_blocks(a,b,d):
        raise ValueError("Раздел уже начался. Дождитесь решения мирной конференции.")
    root=pair(a,b)
    for k,w in list(d["wars"].items()):
        if w["root"]==root or k==root:
            world.end_war(w["a"],w["b"])
            db.war_delete_pair(w["a"],w["b"])
            del d["wars"][k]
    world.end_war(a,b)
    db.war_delete_pair(a,b)
    write(KEY,d)
    invalidate()


def victims(c):
    return c.get("victims",[c["victim"]])


def frozen_states(d):
    return set(d.get("fallen",{})) | {k for c in d["conferences"].values() for k in victims(c)}


def war_fronts(d):
    """Use actual calls to arms, never a country's entire alliance roster."""
    live={pair(a,b):(a,b) for a,b in world.wars()}
    roots={}
    for key,(a,b) in live.items():
        w=d["wars"].get(key,dict(a=a,b=b))
        if w.get("civil"):
            continue
        root=w.get("root",key)
        if root not in live:
            root=key
        first=d["wars"].get(root)
        x,y=(first["a"],first["b"]) if first else live[root]
        g=roots.setdefault(root,dict(root=root,left=[x],right=[y]))
        for side,member in (("left",w["a"]),("right",w["b"])):
            if member not in g[side]:
                g[side].append(member)
    if not roots:
        return []
    import blocs
    groups=[b for b in blocs.all_blocs().values() if blocs.is_active(b)]
    declared=world.war_allies()
    gone=world.annexed_map()
    masters=world._load("vassals",{})
    for g in roots.values():
        for side in ("left","right"):
            team=g[side]
            lead=team[0]
            if masters.get(lead) in team:
                lead=masters[lead]
            lead=next((b["leader"] for b in groups if lead in b["members"] and b["leader"] in team),lead)
            # A change in the bloc cannot promote a surrendered participant.
            if lead in d.get("fallen",{}):
                lead=next((k for k in team if k not in d["fallen"]),lead)
            team.remove(lead)
            team.insert(0,lead)
        # Older Telegram declarations name participating auxiliaries explicitly.
        # Only a country with a fighting front can lead the side.
        a,b=live[g["root"]]
        for x,y in ((a,b),(b,a)):
            roster=declared.get(f"{x}|{y}",{})
            for slot,principal in (("a",x),("b",y)):
                team=g["left"] if principal in g["left"] else g["right"]
                for k in roster.get(slot,[]):
                    if k not in gone and k not in g["left"] and k not in g["right"]:
                        team.append(k)
    return list(roots.values())


def open_conference(d,victim,scores,occupied):
    if victim in frozen_states(d):
        return
    fronts=war_fronts(d)
    members=[victim]
    roots=[]
    enemies=[]
    pending=[]
    for g in fronts:
        for team,other in ((g["left"],g["right"]),(g["right"],g["left"])):
            if victim not in team:
                continue
            if team[0]!=victim:
                pending.append((g["root"],team[0]))
                continue
            roots.append(g["root"])
            members.extend(k for k in team if k not in members)
            enemies.extend(k for k in other if k not in enemies)
    if pending and not roots:
        root,lead=pending[0]
        d.setdefault("fallen",{})[victim]=dict(root=root,scores=scores)
        msg=f"{name(victim)} прекращает сопротивление. Лидер стороны — {name(lead)}. Условия мира определятся после исхода общей войны."
        notify(victim,msg)
        mapnews.record("peace",victim,"Капитуляция союзника",msg)
        return
    owners=agreements.owners()
    taken={k for c in d["conferences"].values() for k in victims(c)}
    members=[k for k in members if k not in taken and k not in enemies]
    lands=[p for p,v in owners.items() if v in members]
    players=api.players_map()
    scores={k:max(1,int(scores.get(k,1))) for k in enemies if k not in taken}
    for k in members:
        for foe,value in d.get("fallen",{}).get(k,{}).get("scores",{}).items():
            if foe in scores:
                scores[foe]+=value
    if not lands or not scores or not (set(players) & (set(members)|set(scores))):
        return
    for k,x in list(d.get("fallen",{}).items()):
        if x["root"] in roots:
            del d["fallen"][k]
    leader=next(iter(scores))
    # Allocate one ten-point claim per province using largest remainders.
    raw={k:len(lands)*v/sum(scores.values()) for k,v in scores.items()}
    quota={k:int(n) for k,n in raw.items()}
    for k in sorted(raw,key=lambda k:raw[k]-quota[k],reverse=True)[:len(lands)-sum(quota.values())]:
        quota[k]+=1
    now=time.time()
    conf=dict(opened=now,victim=victim,victims=members,leader=leader,roots=roots,owners={p:owners[p] for p in lands},lands=lands,scores=scores,budget={k:v*10 for k,v in quota.items()},
              claims={},ready=[],ends=now+CONFERENCE_SECONDS,version=1)
    for k,count in quota.items():
        if k not in players:
            choices=sorted(lands,key=lambda p:occupied.get(p)!=k)
            for pid in [p for p in choices if p not in conf["claims"]][:count]:
                conf["claims"][pid]={"by":k,"to":k,"cost":10}
            conf["ready"].append(k)
        else:
            notify(k,f"Капитуляция страны {name(victim)}. В /app открыта мирная конференция на 48 реальных часов. До решения сохраняется текущая линия контроля.")
    for k in members:
        notify(k,"Капитуляция. До решения мирной конференции действует статус-кво. Боевые действия остановлены.")
    d["conferences"][victim]=conf
    d["claims"]={key:x for key,x in d["claims"].items() if not set(members).intersection((x["a"],x["b"]))}
    mapnews.record("peace",victim,"Открыта мирная конференция",
                   f"Лидер победителей — {name(leader)}. Капитулировали — "+", ".join(map(name,members))+".")


def settlement(d,c):
    victim=c["victim"]
    owners=agreements.owners()
    gone=world.direct_annexations()
    changes={pid:x["to"] for pid,x in c["claims"].items()
             if owners.get(pid)==c.get("owners",{}).get(pid,victim) and x["to"] not in gone}
    api._handover(changes)
    remaining=set(agreements.owners().values())
    for k in victims(c):
        gained=[dest for p,dest in changes.items() if owners[p]==k]
        if gained and k not in remaining:
            gone[k]=max(set(gained),key=lambda iso:(gained.count(iso),iso))
    write("annexed",gone)
    for a,b in list(world.wars()):
        key=pair(a,b)
        root=d["wars"].get(key,{}).get("root",key)
        if (root in c["roots"] if "roots" in c else victim in (a,b)) or a in gone or b in gone:
            world.end_war(a,b)
            db.war_delete_pair(a,b)
            d["wars"].pop(key,None)
    del d["conferences"][victim]
    names=agreements.area_names()
    result=" · ".join(name(k)+" — "+", ".join(names[p] for p,v in changes.items() if v==k) for k in sorted(set(changes.values())))
    mapnews.record("peace",victim,"Мирная конференция завершена",name(victim)+". "+(result or "Границы сохранены."))
    invalidate()


def conference(d,a,b,p):
    c=d["conferences"].get(b)
    if not c or a not in c["budget"] or c["ends"]<=time.time():
        raise ValueError("Нет открытой конференции")
    if p.get("version")!=c["version"]:
        raise ValueError("Предложения изменились. Обновите карту")
    claims=c["claims"]
    if p["op"]=="ready":
        if a not in c["ready"]:
            c["ready"].append(a)
    else:
        target=p.get("recipient",a)
        if target not in c["budget"]:
            raise ValueError("Укажите участника конференции")
        ids=p.get("areas",[])
        if not isinstance(ids,list) or not ids or not set(ids)<=set(c["lands"]):
            raise ValueError("Выберите области побеждённой страны")
        for pid in set(ids):
            prev=claims.get(pid)
            if prev and prev["by"]==a and prev["to"]==target:
                del claims[pid]
            else:
                cost=10 if not prev else prev["cost"]+(0 if prev["by"]==a else 1)
                claims[pid]=dict(by=a,to=target,cost=cost)
                if prev and prev["by"]!=a and prev["by"] in c["ready"] and prev["by"] in api.players_map():
                    c["ready"].remove(prev["by"])
        if sum(v["cost"] for v in claims.values() if v["by"]==a)>c["budget"][a]:
            raise ValueError("Не хватает очков. Снимите часть заявок")
        if a in c["ready"]:
            c["ready"].remove(a)
    c["version"]+=1
    if set(c["budget"])==set(c["ready"]):
        settlement(d,c)
    return "Решение сохранено"

IDENTITY_COST={"name":3,"flag":2,"capital":5,"capitalName":2,"ideology":10}
IDEOLOGIES={"democracy":"Демократия","fascism":"Фашизм","communism":"Коммунизм",
            "monarchism":"Монархизм","nationalism":"Национализм"}


def identity(d,k,changes,land,creating=False,version=None):
    """Only the campaign endpoint may change published state symbols."""
    import re
    import society
    from worldbank import COUNTRIES
    if not isinstance(changes,dict) or changes.keys()-IDENTITY_COST.keys():
        raise ValueError("Проверьте параметры страны")
    profiles=d.setdefault("identities",{})
    old=profiles.get(k,{})
    if not creating and version!=old.get("version",0):
        raise ValueError("Данные страны обновились. Откройте настройки заново.")
    profile={} if creating else dict(old)
    changed=[]
    for field,value in changes.items():
        if not isinstance(value,str):
            raise ValueError("Неверное значение поля")
        if field in ("name","capitalName"):
            value=" ".join(value.split())
            if not re.fullmatch(r"[А-Яа-яЁёA-Za-zÀ-ÖØ-öø-ÿІіЇїЄєҐґ0-9][А-Яа-яЁёA-Za-zÀ-ÖØ-öø-ÿІіЇїЄєҐґ0-9 .’'()«»–-]{0,47}",value):
                raise ValueError("Название до 48 знаков. Используйте буквы, цифры, пробелы и дефисы.")
            if field=="name" and (len(value)<3 or not any(ch.isalpha() for ch in value)):
                raise ValueError("Название страны должно содержать буквы и хотя бы три знака")
            if field=="name" and (COUNTRIES.get(value.lower(),k)!=k or COUNTRIES.get("="+value.lower(),k)!=k
                    or value.upper() in ISO_RU and value.upper()!=k
                    or any(x!=k and v.get("name","").casefold()==value.casefold() for x,v in profiles.items())
                    or any(x!=k and n.casefold()==value.casefold() for x,n in ISO_RU.items())):
                raise ValueError("Такое название уже занято")
        elif field=="capital" and value not in land:
            raise ValueError("Столица должна быть в подконтрольной области страны")
        elif field=="flag":
            if value not in ISO_RU and not re.fullmatch(r"rgb:[A-Za-z0-9+/]{9600}",value):
                raise ValueError("Неверный формат флага")
        elif field=="ideology" and value not in IDEOLOGIES:
            raise ValueError("Неизвестная идеология")
        if profile.get(field)!=value:
            profile[field]=value
            changed.append(field)
    if "name" in changed:
        profile.pop("courseName",None)
    if "ideology" in changed:
        profile.pop("head",None)
    if "capital" in changed and "capitalName" not in changes:
        profile.pop("capitalName",None)
    if not creating and not changed:
        raise ValueError("Изменений нет")
    if creating and not profile and not old:
        return 0
    profile["version"]=old.get("version",0)+1
    profiles[k]=profile
    if "ideology" in changed:
        society.set_profile_field(k,"ideology",IDEOLOGIES[profile["ideology"]])
    return 0 if creating else sum(IDENTITY_COST[x] for x in changed)


def reform(d,a,p):
    import economy
    import simulation
    if a in frozen_states(d) or a in world.annexed_map():
        raise ValueError("Изменения недоступны до окончания раздела")
    control=(simulation.clock() or {}).get("control",{})
    land={pid for pid,k in agreements.owners().items() if k==a and control.get(pid,a)==a}
    if not land:
        raise ValueError("Нет собственных областей под контролем")
    before=name(a)
    loss=identity(d,a,p.get("identity"),land,version=p.get("version"))
    db.bump_state(a,d_stab=-loss)
    economy.invalidate()
    profile=d["identities"][a]
    fields=p["identity"]
    parts=[before+" · "+a]
    if "name" in fields:
        parts.append("Новое название — "+profile["name"])
    if "capital" in fields or "capitalName" in fields:
        parts.append("Столица — "+(profile.get("capitalName") or agreements.area_names()[profile["capital"]]))
    if "flag" in fields:
        parts.append("Утверждён новый флаг")
    if "ideology" in fields:
        parts.append("Идеология — "+IDEOLOGIES[profile["ideology"]])
    mapnews.record("diplomacy",a,"Государственные реформы",". ".join(parts)+".")
    write(KEY,d)
    invalidate()
    return f"Изменения приняты. Стабильность −{loss} п. п."


def liberation_options(d,owner):
    """Use current titles and control. Province prefixes only suggest a starting selection."""
    import simulation
    annexed=world.annexed_map()
    frozen=frozen_states(d)
    if not owner or owner in frozen or owner in annexed:
        return {},{}
    titles=agreements.owners()
    control=(simulation.clock() or {}).get("control",{})
    enemies={k for w in world.wars() if owner in w for k in w}
    autonomy=d.get("autonomy",{})
    protected={pid for deal in autonomy.values() for pid in deal["areas"]}
    land={pid:k for pid,k in titles.items() if k not in frozen and pid not in protected
          and (k==owner or k in enemies) and control.get(pid,k)==owner}
    if not land:
        return {},{}
    excluded=set(titles.values()) | frozen | set(autonomy) | set(world._load("vassals",{}))
    excluded.update(k for w in world.wars() for k in w)
    codes={pid.split("-")[0] for pid in agreements.atlas()["ids"]} | set(annexed)
    options={k:dict(name=ISO_RU[k] if k in d.get("identities",{}) else name(k),areas=[]) for k in sorted(codes & ISO_RU.keys() - excluded)
             if annexed.get(k,owner)==owner}
    for pid,k in land.items():
        code=pid.split("-")[0]
        if k==owner and code in options:
            options[code]["areas"].append(pid)
    return options,land


def liberate(d,a,b,p):
    import aiwars
    import simulation
    options,land=liberation_options(d,a)
    areas=p.get("areas")
    status=p.get("status","independent")
    if (b not in options or status not in ("independent","puppet") or not isinstance(areas,list)
            or not areas or not all(isinstance(pid,str) and pid in land for pid in areas)
            or len(set(areas))!=len(areas)):
        raise ValueError("Выберите доступные области. Проверьте владельцев и контроль на карте.")
    titles={pid:land[pid] for pid in areas}
    if "owners" in p:
        stale=p["owners"]!=titles
    else:
        stale=sorted(areas)!=sorted(options[b]["areas"]) or "status" in p
    if stale:
        raise ValueError("Границы изменились. Откройте список освобождения заново.")
    if status=="puppet" and aiwars.suzerain_of(a):
        raise ValueError("Зависимая страна не может создавать собственных вассалов.")
    remaining=agreements.owners()
    for pid in areas:
        del remaining[pid]
    control=(simulation.clock() or {}).get("control",{})
    if not any(k==a and control.get(pid,a)==a for pid,k in remaining.items()):
        raise ValueError("Оставьте себе хотя бы одну подконтрольную область.")
    foes=set(titles.values())-{a}
    if foes-set(remaining.values()):
        raise ValueError("Последнюю область противника можно получить только по итогам мира.")
    rel=relations(d)
    if any(b in rel["allies"].get(k,[]) or any(set(t)=={b,k} for t in rel["pact"]) for k in foes):
        raise ValueError("У создаваемой страны действует пакт или союз с противником.")
    if "identity" in p or b in d.get("identities",{}):
        identity(d,b,p.get("identity",{}),areas,creating=True)
    label=d.get("identities",{}).get(b,{}).get("name") or ISO_RU[b]
    gone=world.direct_annexations()
    if b in gone:
        # Keep the former overlord's other holdings, including its colonies.
        current=agreements._base_owners(api._terr_all())
        # Preserve existing occupations on territories left behind.
        api._update_map(api.TERR_KEY,{pid:a for pid,k in current.items() if k==b and pid not in areas})
        del gone[b]
        for sub,master in list(gone.items()):
            if master==b:
                gone[sub]=a
        write("annexed",gone)
    aiwars.release_vassal(b)
    api._handover(dict.fromkeys(areas,b))
    d.setdefault("released",{})[b]=areas
    if status=="puppet":
        ok,error=aiwars.set_vassal(b,a)
        if not ok:
            raise ValueError(error)
        headline="Образование зависимого государства"
        text=f"{label} получает собственное правительство. Сюзерен — {name(a)}."
    else:
        headline="Провозглашение независимости"
        text=f"{name(a)} признаёт независимость нового государства — {label}."
    for foe in sorted(foes):
        origin=d["wars"].get(pair(a,foe),{})
        x,y=(foe,b) if origin.get("b")==a else (b,foe)
        world.add_war(x,y)
        db.war_get_or_create(x,y)
        d["wars"][pair(b,foe)]=dict(a=x,b=y,root=origin.get("root",pair(a,foe)),ts=time.time())
        text+=f" {label} вступает в войну против страны {name(foe)}."
    for foe in foes:
        notify(foe,text)
    names=agreements.area_names()
    mapnews.record("diplomacy",a,headline,text+" Области — "+", ".join(names[i] for i in areas))
    notify(b,text)
    invalidate()
    return text


def protected(d,k):
    until=d.get("revoltGrace",{}).get(k)
    return bool(until and now_rp().toordinal()<until)


def npc_diplomacy(d,today,players):
    import aiwars
    from collections import Counter,defaultdict
    if not (d["claims"] or world.wars()) or today-d.get("lastCouncil",0)<14:
        return
    d["lastCouncil"]=today
    owners=agreements.owners()
    size=Counter(owners.values())
    rel=relations(d)
    bots=set(size)-set(players)-set(rel["subjects"])-frozen_states(d)-set(world.annexed_map())
    enemies=defaultdict(set)
    for a,b in world.wars():
        enemies[a].add(b)
        enemies[b].add(a)
    for x in d["claims"].values():
        enemies[x["b"]].add(x["a"])
    for a in sorted(bots & enemies.keys()):
        for b in sorted(bots & enemies.keys()):
            if b<=a or b in enemies[a] or a in enemies[b] or not enemies[a]&enemies[b]:
                continue
            if b in rel["allies"].get(a,[]) or any(set(p)=={a,b} for p in rel["embargo"]):
                continue
            if aiwars.add_alliance(a,b):
                mapnews.record("diplomacy",a,"Оборонительный союз",f"{name(a)} и {name(b)} объединяются перед общей угрозой со стороны {name(sorted(enemies[a]&enemies[b])[0])}.",other=b,style="alliance")
                return
    if not d["claims"]:
        return
    neighbors=defaultdict(set)
    for pid,(_,near) in agreements._strategic_map().items():
        neighbors[owners.get(pid)].update(owners.get(n) for n in near)
    for x in d["claims"].values():
        a,b=x["a"],x["b"]
        if b not in bots or size[b]>=size[a] or any(to==b for _,to in rel["guarantee"]):
            continue
        for k in sorted((neighbors[b]&bots)-{a,b},key=lambda i:(-size[i],i)):
            if size[k]<=size[b] or enemies.get(k) or a in rel["allies"].get(k,[]):
                continue
            if a not in neighbors[k] and k not in rel["allies"].get(b,[]):
                continue
            if any(set(p)=={k,a} for p in rel["pact"]) or [a,k] in rel["guarantee"]:
                continue
            if sum(src==k for src,_ in rel["guarantee"])>=2:
                continue
            d["treaties"].setdefault("guarantee",[]).append([k,b])
            mapnews.record("diplomacy",k,"Гарантия независимости",f"{name(k)} обещает защитить {name(b)} в случае нападения.",other=b)
            return


# Province references are atlas IDs. Never move a capital onto ceded land.
SOVIET_CAPITALS={
    "ARM":(958,"Ереван"), "AZE":(877,"Баку"), "BLR":(487,"Минск"),
    "EST":(746,"Таллин"), "GEO":(861,"Тбилиси"), "KAZ":(560,"Алма-Ата"),
    "KGZ":(953,"Бишкек"), "LTU":(568,"Вильнюс"), "LVA":(749,"Рига"),
    "MDA":(1804,"Кишинёв"), "TJK":(566,"Душанбе"), "TKM":(1807,"Ашхабад"),
    "UKR":(480,"Киев"), "UZB":(545,"Ташкент")
}


def political_calendar(d):
    if not rptime.get_rp_datetime().get("year"):
        return
    now=now_rp()
    today=now.toordinal()
    players=api.players_map()
    import transition
    transition.calendar(now,d,int(db.get_setting("rp_start_year") or now.year),players)
    npc_diplomacy(d,today,players)
    timers=d.setdefault("stabilityClock",{})
    for k in list(timers):
        if k not in players:
            del timers[k]
    for k in players:
        last=timers.setdefault(k,today)
        periods=(today-last)//90
        if periods>0:
            db.bump_state(k,d_stab=-min(periods,100))
            timers[k]+=90*periods
            invalidate()
        elif today<last:
            timers[k]=today
    start=int(db.get_setting("rp_start_year") or now.year)
    if d.get("sovietTransition") or not 1922<=start<=1991 or (start<1991 and now<datetime(1991,12,26)):
        return
    import historical_maps, simulation
    frozen=frozen_states(d)
    if "RUS" in frozen:
        return
    owners=agreements.owners()
    gone=world.annexed_map()
    transfers=api._terr_all()
    occupied=(simulation.clock() or {}).get("control",{})
    successors=set(historical_maps.USSR.split())-set(owners.values())-set(gone)-frozen
    lands={}
    for pid,k in zip(agreements.atlas()["ids"],historical_maps.scenario(1992)):
        if k in successors and owners.get(pid)=="RUS" and pid not in transfers and pid not in occupied:
            lands[pid]=k
    d["sovietTransition"]=today
    uprising=d.get("sovietUprising")
    if uprising and uprising!="pending" and war("RUS",uprising):
        world.end_war("RUS",uprising)
        db.war_delete_pair("RUS",uprising)
        d["wars"].pop(pair("RUS",uprising),None)
        write("annexed",{**world.direct_annexations(),uprising:"RUS"})
        d.get("released",{}).pop(uprising,None)
        d.get("rebels",{}).pop(uprising,None)
    d["sovietUprising"]="ended"
    import economy
    economy.invalidate()
    # The 1991 starting atlas already represents the republics.
    born=set(lands.values())
    if start==1991 and now.year==1991:
        born.update(set(historical_maps.USSR.split()) & set(owners.values()) - frozen)
    if not born or "RUS" in gone or "RUS" not in owners.values():
        return
    api._handover(lands)
    for k in set(lands.values()):
        d.setdefault("released",{})[k]=[p for p,v in lands.items() if v==k]
    profile=d.setdefault("identities",{}).setdefault("RUS",{})
    if profile.get("name") in (None,"СССР","Советский Союз"):
        profile.update(name="Россия",flag="RUS",version=profile.get("version",0)+1)
    for k in sorted(born):
        if k in players:
            notify(k,"Ваша республика получила независимость. Управление сохранено. Откройте /app.")
        idx,label=SOVIET_CAPITALS[k]
        pid=agreements.atlas()["ids"][idx]
        if lands.get(pid,owners.get(pid))!=k or pid in occupied:
            continue
        capital=d["identities"].setdefault(k,{})
        if not (capital.get("capital") or capital.get("capitalName")):
            capital.update(capital=pid,capitalName=label,version=capital.get("version",0)+1)
    for k in born|{"RUS"}:
        db.bump_state(k,d_stab=18-db.get_state(k)["stability"])
        d.setdefault("revoltGrace",{})[k]=now.replace(year=now.year+2,day=min(now.day,28) if now.month==2 else now.day).toordinal()
    mapnews.record("domestic","RUS","Распад СССР","Независимость получили "+", ".join(ISO_RU.get(k,k) for k in sorted(born))+". В государствах-преемниках действует двухлетняя защита от мятежей.")
    invalidate()


def act(uid,p,*,published=False):
    import aiwars
    with api._save_lock,db.tx():
        a,b,op=api._player_iso(uid),p.get("to"),p.get("op")
        if not a or a!=p.get("expectedPlayer") or api.players_map().get(a)!=uid:
            raise ValueError("Проверьте страну")
        if op in ("focus","cancelFocus"):
            import focuses
            return focuses.start(read(),a,p)
        if op=="domestic":
            raise ValueError("Для повышения стабильности напишите РП-новость в канале новостей")
        if op=="identity":
            return reform(read(),a,p)
        if (b not in ISO_RU and b not in read().get("rebels",{})) or a==b or (b in world.annexed_map() and op!="liberate"):
            raise ValueError("Укажите другую действующую страну")
        d=read()
        if op=="liberate":
            text=liberate(d,a,b,p)
        elif op in ("justify","declare"):
            if b not in agreements.owners().values():
                raise ValueError("Страны нет на карте кампании")
            text=justify(d,a,b,op=="declare")
        elif op in ("ready","claim"):
            text=conference(d,a,b,p)
        elif op in ("join","decline"):
            foe=p.get("foe")
            if not war(b,foe) or not any(i["side"]==b and i["foe"]==foe for i in invitations(d,a)):
                raise ValueError("Призыв уже недоступен")
            if op=="join":
                join(d,a,b,foe)
                text="Вы вступили в войну"
            else:
                d["wars"][pair(b,foe)].setdefault("refused",[]).append(a)
                text=f"{name(a)} отказывается вступать в войну на стороне страны {name(b)}."
                mapnews.record("diplomacy",a,"Ответ союзника",text)
        else:
            if op=="leave":
                import blocs
                changed=aiwars.remove_alliance(a,b)
                for key,group in blocs.blocs_of(a):
                    if b in group["members"] and not changed:
                        blocs.leave(key,a)
                        changed=True
                        break
                if not changed:
                    raise ValueError("Нет действующего союза")
                text=f"{name(a)} выходит из союза со страной {name(b)}."
            elif op in ("give","improve"):
                if war(a,b) or a in frozen_states(d) or b in frozen_states(d):
                    raise ValueError("Действие недоступно до заключения мира")
                if op=="give":
                    kind=p.get("kind")
                    if kind not in ("passage","dock"):
                        raise ValueError("Неизвестное право")
                    lst=d["treaties"].setdefault(kind,[])
                    if [b,a] in lst:
                        raise ValueError("Разрешение уже действует")
                    lst.append([b,a])
                    text=f"{name(a)} даёт стране {name(b)} разрешение «{KINDS[kind]}»."
                else:
                    scores=d["effects"].setdefault("goodwill",{})
                    key=pair(a,b)
                    if scores.get(key,0)>=100:
                        raise ValueError("Отношения уже улучшены до предела")
                    cost=improve_cost(a)
                    deals=agreements.read()
                    balance=api._ctry_all().get(a,{}).get("country",{}).get("treasuryBase",0)
                    if (api._num(balance) or 0)+deals["cash"].get(a,0)<cost:
                        raise ValueError("На дипломатическую кампанию не хватает средств")
                    deals["cash"][a]=round(deals["cash"].get(a,0)-cost,6)
                    write(agreements.KEY,deals)
                    scores[key]=min(100,scores.get(key,0)+12)
                    text=f"{name(a)} проводит дипломатическую кампанию в стране {name(b)}."
            elif op=="embargo":
                lst=d["treaties"].setdefault("embargo",[])
                if "enabled" in p and bool(p["enabled"])==([a,b] in lst):
                    return "Эмбарго уже действует" if p["enabled"] else "Эмбарго уже снято"
                if [a,b] in lst:
                    lst.remove([a,b])
                    verb="снимает"
                else:
                    lst.append([a,b])
                    verb="вводит"
                text=f"{name(a)} {verb} эмбарго в отношении страны {name(b)}."
            elif op=="revoke":
                kind=p.get("kind")
                lst=d["treaties"].get(kind,[])
                edge=[b,a] if kind in ("passage","dock") and p.get("direction")=="in" else [a,b]
                if kind=="pact" and edge not in lst:
                    edge.reverse()
                if kind=="guarantee" and edge not in lst:
                    import guarantees
                    state=guarantees._state()
                    if [a,b] not in relations(d)["guarantee"]:
                        raise ValueError("Нет гарантии")
                    state["given"].pop(b,None)
                    guarantees._save(state)
                elif kind in ("pact","guarantee","passage","dock") and edge in lst:
                    lst.remove(edge)
                else:
                    raise ValueError("Нет договора")
                text=f"{name(a)} прекращает договор «{KINDS[kind]}» со страной {name(b)}."
            elif op in ("integrate","release"):
                if aiwars.suzerain_of(b)!=a or world.at_war(b) or a in frozen_states(d) or b in frozen_states(d):
                    raise ValueError("Нужна ваша зависимая страна в мирное время")
                old=d.get("autonomy",{}).pop(b,None)
                if op=="integrate":
                    gone=world.annexed_map()
                    gone[b]=a
                    write("annexed",gone)
                    text=f"{name(a)} присоединяет зависимую страну {name(b)}."
                else:
                    if old:
                        current=agreements.owners()
                        api._handover({pid:b for pid in old["areas"] if current.get(pid)==a})
                    text=f"{name(a)} признаёт независимость страны {name(b)}."
                aiwars.release_vassal(b)
                notify(b,text)
                invalidate()
            else:
                raise ValueError("Нет такого действия")
            mapnews.record("diplomacy",a,"Внешняя политика",text,other=b,style="alliance" if op=="leave" else None)
        write(KEY,d)
        return text


def invitations(d,k):
    rel=relations(d)
    result=[]
    frozen=frozen_states(d)
    for w in d["wars"].values():
        a,b=w["a"],w["b"]
        if any(n in frozen for n in (a,b,k)):
            continue
        if not k or k in (a,b) or k in w.get("refused",[]) or not war(a,b):
            continue
        for side,foe in ((b,a),(a,b)):
            if (k in rel["allies"].get(side,[]) or side==b and [k,side] in rel["guarantee"]
                or rel["subjects"].get(k)==side or rel["subjects"].get(side)==k):
                if not war(k,foe) and not war(k,side) and k not in rel["allies"].get(foe,[]):
                    result.append(dict(side=side,foe=foe))
                    break
    return result


def improve_cost(k):
    base=world._load("campaign_rates",{}).get(k,[0])[0]
    return max(.2,round(base/.12*.008,1))


def view(k):
    d=read()
    rel=relations(d)
    try:
        now=now_rp().isoformat()
    except ValueError:
        now=""
    defenders=auto(d)
    available=available_states(d)
    options,land=liberation_options(d,k)
    import focuses
    return dict(**rel,focuses=focuses.view(d,k),programs={},identityCost=IDENTITY_COST,stability=db.get_state(k)["stability"] if k else None,liberation=options,liberationLand=land,available=sorted(available),improveCost=improve_cost(k),frozen=sorted(frozen_states(d)),fronts=war_fronts(d),fallen=sorted(d.get("fallen",{})),defending=[iso for iso in defenders if iso in api.players_map()],claims=[dict(c,ready=ready(c,now)) for c in d["claims"].values() if claim_allowed(rel,c,available)],
                invitations=invitations(d,k),auto=defenders.get(k,[]),
                conferences=[c for c in d["conferences"].values() if k in c["budget"] or k in victims(c)],
                autonomy={v:x["master"] for v,x in d.get("autonomy",{}).items()})


def tick():
    with api._save_lock,db.tx():
        d=read()
        before=json.dumps(world._load(KEY,{}),sort_keys=True)
        import focuses
        political_calendar(d)
        focuses.tick(d)
        for k,w in list(d["wars"].items()):
            if not war(w["a"],w["b"]):
                del d["wars"][k]
        for a,b in list(world.wars()):
            register(d,a,b)
        available=available_states(d) if d["claims"] else set()
        rel=relations(d) if d["claims"] else None
        for key,x in list(d["claims"].items()):
            if not claim_allowed(rel,x,available):
                del d["claims"][key]
            elif not x.get("alerted") and ready(x,now_rp().isoformat()):
                if x.get("automatic") and x["a"] not in api.players_map():
                    try:
                        justify(d,x["a"],x["b"],True)
                    except ValueError as exc:
                        del d["claims"][key]
                        mapnews.record("propaganda",x["a"],"Подготовка войны отменена",str(exc))
                    continue
                x["alerted"]=True
                text=ready_notice(x)
                mapnews.record("propaganda",x["a"],"Оправдание готово",text,other=x["b"])
                for k in (x["a"],x["b"]):
                    notify(k,text)
        for k,conflict in list(d.get("civilWars",{}).items()):
            if not war(k,conflict["code"]):
                del d["civilWars"][k]
        live={pair(a,b) for a,b in world.wars()}
        for k,x in list(d.get("fallen",{}).items()):
            if x["root"] not in live or not world.at_war(k):
                del d["fallen"][k]
        for victim,c in list(d["conferences"].items()):
            if not world.at_war(victim):
                del d["conferences"][victim]
            elif c["ends"]<=time.time():
                settlement(d,c)
        if json.dumps(d,sort_keys=True)!=before:
            write(KEY,d)
        # A country can capitulate after the alert was queued and before delivery.
        queued=world._load(OUTBOX,[])
        live={ready_notice(x) for x in d["claims"].values() if x.get("alerted")}
        pending=[entry for entry in queued if not entry[2].startswith("Обоснование войны ") or entry[2] in live]
        if len(pending)!=len(queued):
            write(OUTBOX,pending)
        return pending[:5]


def next_post():
    with api._save_lock,db.tx():
        d=read()
        if d.get("postQueue"):
            item=d["postQueue"].pop(0)
            write(KEY,d)
            return item


async def review_queue():
    from actions import review_post
    while True:
        try:
            item=await asyncio.to_thread(next_post)
            if item:
                uid,iso,text=item
                result=await review_post(uid,iso,text)
                if result and api.players_map().get(iso)==uid:
                    with api._save_lock:
                        notify(iso,result)
        except Exception:
            log.exception("Не удалось проверить обращение")
        await asyncio.sleep(5)


async def scheduler(bot):
    retries={}
    worker=asyncio.create_task(review_queue())
    asyncio.current_task().add_done_callback(lambda _:worker.cancel())
    while True:
        try:
            for uid,iso,msg in await asyncio.to_thread(tick):
                key=(uid,iso,msg)
                try:
                    if api.players_map().get(iso)==uid:
                        await bot.send_message(uid,html.escape(msg))
                except Exception:
                    retries[key]=retries.get(key,0)+1
                    if retries[key]<3:
                        continue
                    log.warning("Не доставлено уведомление %s, событие доступно на карте",iso)
                retries.pop(key,None)
                with api._save_lock:
                    q=world._load(OUTBOX,[])
                    if [uid,iso,msg] in q:
                        q.remove([uid,iso,msg])
                        write(OUTBOX,q)
        except Exception:
            log.exception("Ошибка обновления кампании")
        await asyncio.sleep(5)


def program_command(text):
    import re
    return re.fullmatch(r"(реформа|социальная реформа|помощь населению|пропаганда|пост)(?:\s*:\s*(.+))?",text.strip(),re.I|re.S)


async def from_text(uid,iso,text,bot,news=False):
    """Only explicit orders issued by the occupying player can alter the map."""
    import re
    from worldbank import find_countries
    if not iso or api._player_iso(uid)!=iso or api.players_map().get(iso)!=uid:
        return None
    command=program_command(text)
    if command and not news:
        raise ValueError("Напишите полноценную РП-новость в новостях вашей страны. Покупка стабильности отключена.")
    if news:
        db.add_world_event("news",iso,1,name(iso)+" · "+text[:1500],rptime.get_rp_datetime().get("year"))
    import transition
    import treaties
    if transition.german_request(text) or (news and treaties.candidate(text) and not re.fullmatch(r"предложить (?:пакт|союз) [a-z]{3}",text.strip(),re.I)):
        return "Ответьте на сообщение с предложением командой /otvet и названием страны, например /otvet США."
    line=text.strip(" #.\n")
    if re.search(r"\b(?:не|если|возможно|планируем|обсуждаем|или|планирует|может|хочет)\b|[?«»]",line,re.I):
        return None
    # In a news post the player may name their country as the subject.
    subject=re.match(r"^(.{2,48}?)\s+(?=(?:вводит|снимает|предлагает|гарантирует|просит|запрашивает|начинает|выходит)\b)",line,re.I)
    if subject:
        if subject[1].upper()!=iso and set(find_countries(subject[1]))!={iso}:
            return None
        line=line[subject.end():]
    for pattern,op in ((r"(?:вводим|ввести|ввожу|вводит)\s+эмбарго|эмбарго","embargo"),
                       (r"(?:снять|снимает|снимаем)\s+эмбарго","lift"),
                       (r"предлагаем союз|предложить союз|предлагает союз|предлагаю союз","alliance"),
                       (r"(?:выйти|выходим|выходит) из (?:альянса|союза)","leave"),
                       (r"(?:предложить|предлагаем|предлагает|предлагаю) пакт(?: о ненападении)?","pact"),
                       (r"(?:запросить|просим|просит|запрашивает) (?:право )?проход(?:а)?(?: войск)?","passage"),
                       (r"гарантируем защиту|гарантирует защиту|дать гарантию","guarantee"),
                       (r"оправдать войну|(?:начать|начинает) оправдание(?: войны)?","justify")):
        m=re.fullmatch("(?:"+pattern+r")\s+(?:(?:против|с|со|у|через|на|для)\s+)?([^.;\n]{2,65})",line,re.I)
        if not m:
            continue
        target=m[1].strip().upper()
        found=[target] if target in ISO_RU else list(set(find_countries(m[1]))-{iso})
        if len(found)!=1:
            raise ValueError("Укажите одну страну или её код на карте")
        p=dict(expectedPlayer=iso,op=op,to=found[0])
        if op in ("lift","embargo"):
            p.update(op="embargo",enabled=op=="embargo")
        if op in KINDS:
            vote=await treaties.map_review(uid,p)
            x=await db.arun(agreements.submit,uid,p,vote=vote)
            if x["status"]=="pending":
                await agreements.notify(bot,x)
            return agreements.decision_text(x)+" "+x["terms"]
        return await db.arun(act,uid,p)
    if re.match(r"^(?:приказ|ход)\s+",line,re.I):
        import mapwar,moveorders
        pairs=[p for p in world.wars() if iso in p and mapwar.enabled(dict(a=p[0],b=p[1]))]
        if len(pairs)!=1:
            raise ValueError("Выберите войну в /war → Написать ход")
        spec=await moveorders.interpret(line.split(None,1)[1])
        wid=await db.arun(db.war_get_or_create,*pairs[0])
        return await db.arun(mapwar.order,uid,wid,spec["mode"],spec)
    return None


def rates(countries):
    # Bot GDP/budgets are in dollars. The map stores billions.
    players=set(api.players_map())
    rows={}
    for k in players:
        row=countries.get(k) or {}
        gdp=api._num(row.get("gdp"))
        if gdp and gdp>0:
            rows[k]=[round(gdp/1e9*.12,6),round((api._num(row.get("budget")) or 0)/1e9,6)]
    if rows and rows!=world._load("campaign_rates",{}):
        write("campaign_rates",rows)


def accrual(records, steps):
    rates=world._load("campaign_rates",{})
    for k,rec in records.items():
        data=rec["country"]
        if k not in rates:
            continue
        base,budget=rates[k]
        amount=data.get("treasuryBase",base)
        if not isinstance(amount,(int,float)) or not math.isfinite(amount):
            amount=base
        days=steps/365
        # Apply budget to a player's own balance only. Loans are accounted for separately.
        income=budget*days
        refill=max(0,base-amount)*(1-math.exp(-days))*(.5 if budget<0 else 1)
        if k=="RUS" and read().get("sovietStage") and not read().get("sovietTransition"):
            refill=0
        data["treasuryBase"]=round(amount+income+refill,6)
