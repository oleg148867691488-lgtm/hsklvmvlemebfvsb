"""Campaign events for a continuing late Soviet scenario."""
from datetime import datetime
import re
import agreements
import blocs
import database as db
import mapnews
import miniapp_api as api
import world
from histcountries import to_iso

PACT="RUS POL HUN ROU BGR CZE DDR".split()
CANDIDATES="POL HUN CZE ROU BGR EST LVA LTU SVK".split()
VOTE=re.compile(r"(да|нет)\s+([GN]\d+)",re.I)


def german_request(text):
    s=text.lower().replace("ё","е")
    s=re.sub("об[ьъ]ед[еи]н","объедин",s)
    return ("гдр" in s and ("герман" in s or "фрг" in s) and re.search(r"\b(?:объединить|воссоединить|объединени\w*|воссоединени\w*)\b",s)
            and re.search(r"\b(?:предлага\w*|предлож\w*|объединить|воссоединить)\b",s)
            and not re.search(r"\b(отказ\w*|против|может|слух\w*)\b|[?«»]",s))


def player(uid):
    k=api._player_iso(uid)
    if not k or api.players_map().get(k)!=uid:
        raise ValueError("Проверьте /mycountry.")
    return k


def check_germany():
    import campaign as cp
    owners=set(agreements.owners().values())
    if not {"DDR","DEU"}<=owners:
        raise ValueError("На карте должны существовать ФРГ и ГДР.")
    if any(world.at_war(k) for k in ("DDR","DEU")) or cp.war("RUS","USA"):
        raise ValueError("Сначала завершите войну.")
    import simulation
    ctrl=(simulation.clock() or {}).get("control",{})
    if any(ctrl.get(pid,k)!=k for pid,k in agreements.owners().items() if k in ("DDR","DEU")):
        raise ValueError("Сначала урегулируйте оккупацию германских земель.")


def propose(uid,text,target=None):
    import campaign as cp
    with api._save_lock,db.tx():
        k=player(uid)
        if k not in ("RUS","USA","DEU","DDR") or not german_request(text):
            raise ValueError("Предложение могут внести СССР, США, ФРГ или ГДР.")
        check_germany()
        neutral=bool(re.search(r"нейтрал|вне нато|выход\w* из нато|не в[сх]\w* в нато",text,re.I))
        if re.search(r"\bне\s+(?:предлаг|объедин)|выплат|репарац|денег|доллар|млрд|млн|вывод|территор|границ|уступ|санкци|долг",text,re.I) or (not neutral and re.search("нато|услов|если",text,re.I)):
            raise ValueError("Сначала оформите дополнительные условия отдельным договором. Объединение меняет только принадлежность ГДР.")
        d=cp.read()
        if any(key.startswith("G") for key in d.get("summits",{})):
            raise ValueError("Объединение уже на голосовании.")
        voters=[x for x in ("USA","RUS","DEU","DDR") if x!=k and x in api.players_map()]
        key="G"+str(d.get("summitSeq",0)+1)
        d["summitSeq"]=int(key[1:])
        x=dict(wait=voters,author=k,terms=text[:600],neutral=neutral)
        if neutral and "USA" not in api.players_map() and k!="USA" and world.at_war("USA"):
            return "США отказались обсуждать изменение состава НАТО во время войны."
        d.setdefault("summits",{})[key]=x
        title=f"{cp.name(k)} предлагает объединить ФРГ и ГДР. Все земли ГДР перейдут Германии. "+x["terms"]
        mapnews.record("diplomacy",k,"Переговоры об объединении Германии",title)
        for country in voters:
            cp.notify(country,title+f"\n/otvet да {key} или /otvet нет {key}")
        result=finish(d,key)
        if target and target not in voters:
            result=f"{cp.name(target)} поддерживает предложение. "+result
        cp.write(cp.KEY,d)
        return result


def finish(d,key):
    import campaign as cp
    x=d["summits"][key]
    if x["wait"]:
        return f"Договор {key}. Ожидается ответ стран "+", ".join(map(cp.name,x["wait"]))
    if key.startswith("G"):
        check_germany()
        import aiwars
        cp.write("annexed",{**world.direct_annexations(),"DDR":"DEU"})
        aiwars.release_vassal("DDR")
        blocs.leave("warsaw","DDR")
        result="Соглашение подписано. ГДР вошла в состав Германии."
        if x.get("neutral"):
            blocs.leave("nato","DEU")
            d["germanyOutsideNato"]=True
            result+=" По условиям соглашения Германия выходит из НАТО."
        mapnews.record("diplomacy","DEU","Объединение Германии",result)
    else:
        k=x["candidate"]
        if world.at_war(k) or k in world.annexed_map() or k not in agreements.owners().values() or not blocs.is_active(blocs.all_blocs().get("nato",{})):
            raise ValueError("Вступление сейчас невозможно.")
        if not blocs.join("nato",k):
            raise ValueError("Участник уже в блоке.")
        result=cp.name(k)+" вступает в НАТО."
        mapnews.record("diplomacy",k,"Расширение НАТО",result)
    del d["summits"][key]
    cp.invalidate()
    return result


def vote(uid,key,yes):
    import campaign as cp
    with api._save_lock,db.tx():
        k=player(uid)
        d=cp.read()
        x=d.get("summits",{}).get(key)
        if not x or k not in x["wait"]:
            raise ValueError("Нет такого предложения для вашей страны.")
        if not yes:
            del d["summits"][key]
            result=cp.name(k)+f" отклоняет соглашение {key}."
            mapnews.record("diplomacy",k,"Переговоры завершены",result)
        else:
            x["wait"].remove(k)
            result=finish(d,key)
        cp.notify(x["author"],result)
        cp.write(cp.KEY,d)
        return result


def crisis(now,d,start):
    """Cumulative pressure, independent of scheduler frequency."""
    if not 1922<=start<=1990 or d.get("sovietTransition") or now.year<1990 or "RUS" in world.annexed_map():
        return 0
    return min(24,12*(now.year-1990)+now.month)


def calendar(now,d,start,players):
    import campaign as cp
    if not 1922<=start<=1991 or now.year<1955:
        return
    today=now.toordinal()
    groups=blocs.all_blocs()
    if now<datetime(1991,7,1):
        if now.year>=1990 and "nato" not in groups:
            groups.update(blocs._seed(1990))
            blocs.save(groups)
        if "warsaw" not in groups and "RUS" not in world.annexed_map():
            owners=set(agreements.owners().values())
            members=[k for k in PACT if k in owners and not cp.war(k,"RUS")]
            if len(members)>=3 and "RUS" in members:
                groups["warsaw"]=dict(name="Варшавский договор",leader="RUS",members=members,former=[],active=True)
                blocs.save(groups)
    elif not d.get("warsawEnded"):
        d["warsawEnded"]=today
        if groups.pop("warsaw",None):
            blocs.save(groups)
        # Historical bilateral records used by older parties.
        pairs=world._load("alliances",[])
        prior={frozenset(map(to_iso,p)) for p in world._load("hist_alliances_seeded",[]) if len(p)==2}
        keep=[p for p in pairs if not (set(map(to_iso,p))<=set(PACT) and frozenset(map(to_iso,p)) in prior)]
        if len(keep)!=len(pairs):
            cp.write("alliances",keep)
        mapnews.record("diplomacy","RUS","Варшавский договор распущен","Участники прекратили обязательства по коллективной обороне.")
        cp.invalidate()
    stage=crisis(now,d,start)
    if stage>d.get("sovietStage",0) and now<datetime(1991,12,26):
        db.bump_state("RUS",d_stab=-2*(stage-d.get("sovietStage",0)))
        d["sovietStage"]=stage
        import economy
        economy.invalidate()
        if stage in (1,7,13,19,24):
            mapnews.record("domestic","RUS","Кризис союзного бюджета","Дефицит растёт. Республики требуют передачи полномочий.")
    if stage and datetime(1991,8,19)<=now<datetime(1991,12,26) and not d.get("sovietUprising"):
        d["sovietUprising"]="pending"
        mapnews.record("domestic","RUS","Августовское восстание","Выступления против союзной власти переросли в открытый мятеж.")
    if not d.get("sovietTransition") or today-d.get("lastExpansion",0)<60:
        return
    nato=groups.get("nato")
    if not nato:
        nato=blocs._seed(1991)["nato"]
        if d.get("germanyOutsideNato"):
            nato["members"]=[k for k in nato["members"] if k!="DEU"]
        groups["nato"]=nato
        blocs.save(groups)
    if not blocs.is_active(nato):
        return
    owners=set(agreements.owners().values())
    asked=d.setdefault("natoInvited",[])
    for k in CANDIDATES:
        if k not in owners or k in asked or k in nato["members"] or world.at_war(k) or k in world._load("vassals",{}):
            continue
        asked.append(k)
        d["lastExpansion"]=today
        key="N"+str(len(asked))
        leader=nato["leader"]
        wait=[a for a in (leader,k) if a in players]
        d.setdefault("summits",{})[key]=dict(wait=wait,author=leader,candidate=k)
        title="Предложение о вступлении страны "+cp.name(k)+" в НАТО."
        mapnews.record("diplomacy",leader,"Расширение НАТО",title)
        for a in wait:
            cp.notify(a,title+f"\n/otvet да {key} или /otvet нет {key}")
        finish(d,key)
        break
