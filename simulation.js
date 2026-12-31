function initGeometry(data) {
  Object.assign(World,data,{built:true,build:()=>World,rasterize:()=>{}});
  World.provinceAtLatLon = (lat,lon) => {
    let pick=-1, best=Infinity;
    for(const p of World.provinces){
      const dist=(lat-p.lat)**2+(lon-p.lon)**2;
      if(dist<best){best=dist;pick=p.idx;}
    }
    return pick;
  };
  World.seaZoneOf=new Int16Array(World.W*World.H);
  for (const z of World.seaZones) for(const cell of z.cells) {
    const x=(cell%World.seaGrid[0])*World.seaCell;
    const y=Math.floor(cell/World.seaGrid[0])*World.seaCell;
    for(let b=y;b<Math.min(y+World.seaCell,World.H);b++)
      World.seaZoneOf.fill(z.id+1,b*World.W+x,b*World.W+Math.min(World.W,x+World.seaCell));
  }
  Mil.linkHarbours();
  Game.save=()=>false;
  window.Bot={ok:true,isHuman:k=>!!window.players[k],isRemoteHuman:k=>!!window.players[k]};
  window.players={};
}

// Each country may have its own a1, g1 and d1. Keep global combat IDs separate.
function troops(s,k) {
  return Object.values(s.divisions).filter(d=>d.owner===k && !d.dead);
}
function restoreOrders(s,k,record,units) {
  const c=s.countries[k], data=record.country||{}, a=record.army||{};
  c.extraLines ||= [];
  for(const name of Object.keys(data)){
    if(name in c && !['code','wars','dead','isAI','faction','money','gdp','population','stability','puppetOf','access','dock','nap'].includes(name)
       && Object.hasOwn(c,name)) c[name]=data[name];
  }
  c.isAI=false;
  for(const [pid,buildings] of Object.entries(record.buildings||{})){
    const p=s.provinces[World.provinceById[pid]];
    if(p && p.controller===k && !s.imported[k]) { p.buildings=buildings; Econ.restoreBuilt(p); }
  }
  Mil.restoreTheatre(s,k,data.theatre);
  const old=troops(s,k), ids={}, first=!s.imported[k];
  const indexed=new Map(old.map(d=>[d.clientId||d.id,d]));
  const used=new Set();
  if(units) units.forEach((u,i)=>{
    const pi=World.provinceById[u.p];
    if(pi===undefined || !UNIT_TYPES[u.t])return;
    const local=u.id || (a.divisionIds||[])[i] || ('slot'+i);
    let d=indexed.get(local);
    // A snapshot can restore an existing unit in combat, never create
    // fresh troops on land that is now under somebody else's control.
    if((first || !d || used.has(d)) && !Mil.canDeploy(s,c,pi)){
      if(!d || used.has(d) || d.prov!==pi || !d.battleId)return;
    }
    if(!d && first && !used.has(old[i])) d=old[i];
    if(!d || used.has(d)) d=Game.addDivision(s,k,u.t,pi,true);
    d.clientId=local;
    used.add(d);
    ids[local]=d.id;
    if(!u.id && a.divisionIds?.[i]) ids[a.divisionIds[i]]=d.id;
    if(d.battleId)return;
    if(first || !indexed.has(local)){
      d.prov=pi;
      d.strength=u.st??1;
      d.type=u.t;
    }
    d.landing=u.landing||null;
    if(u.tplId)d.tplId=u.tplId;
    const target=World.provinceById[u.m];
    if(target===undefined || target===d.prov){
      d.move=null; d.state='idle'; d.seaZone=null;
    }else if(!d.move || !d.move.path?.length || d.move.path.at(-1)!==target ||
             d.move.i>=d.move.path.length || !!u.air!==!!d.move.air || !!u.sea!==!!d.move.sea){
      d.move=null; d.state='idle'; d.seaZone=null;
      Mil.orderMove(s,[d.id],target,{sea:u.sea,air:u.air});
      d.landing=u.landing||null;
      if(first && d.move && u.progress)d.move.progress=u.progress*d.move.total;
    }else{
      d.state='moving';
    }
  });
  if(units) for(const d of old) if(!used.has(d) && d.state!=='battle') delete s.divisions[d.id];
  for(const d of troops(s,k)){
    ids[d.clientId||d.id]=d.id;
  }
  for(const [id,g] of Object.entries(a.generals||{})){
    s.generals[k+id]={...g,id:k+id,army:g.army?k+g.army:null};
  }
  const assigned=new Set();
  for(const [id,ar] of Object.entries(a.armies||{})){
    const divs=(ar.divs||[]).map(d=>ids[d]).filter(Boolean);
    s.armies[k+id]={...ar,id:k+id,country:k,divs,general:ar.general?k+ar.general:null};
    for(const did of divs){
      const d=s.divisions[did];
      assigned.add(did);
      Armies.bindDivision(d,s.armies[k+id],d.clientId||did,true);
    }
  }
  for(const d of troops(s,k)) if(!assigned.has(d.id)){
    d.army=d.commander=d.aplan=null;
    d.aplanning=0;
  }
  for(const op of a.ops||[])s.armyOps.push({...op,id:k+op.id,army:k+op.army});
  if(units)s.imported[k]=true;
}

function exportUnits(s,k){
  return troops(s,k).map(d=>{
    if(!d.clientId)d.clientId='srv'+d.id;
    const u={id:d.clientId,p:World.provinces[d.prov].id,t:d.type,st:d.strength};
    if(d.landing)u.landing=d.landing;
    if(d.tplId)u.tplId=d.tplId;
    if(d.move && d.move.path.length){
      u.m=World.provinces[d.move.path.at(-1)].id;
      u.progress=d.move.progress/Math.max(0.001,d.move.total);
      u.air=!!d.move.air;u.sea=!!d.move.sea;
    }
    return u;
  });
}

function exportPlayer(s,k,record,until){
  const c=s.countries[k], data=record.country, a=record.army||{};
  for(const key of Object.keys(data)) if(Object.hasOwn(c,key) && !key.startsWith('_')) data[key]=c[key];
  data.theatre=Mil.theatre(s,k);
  data.simulatedUntil=until;
  const buildings={};
  s.provinces.forEach((p,i)=>{if(p.controller===k)buildings[World.provinces[i].id]=p.buildings;});
  record.buildings=buildings;
  const units=exportUnits(s,k);

  if(a.armies){
    a.divisionIds=units.map(u=>u.id);
    for(const id of Object.keys(a.armies)){
      const ar=s.armies[k+id];
      if(!ar){delete a.armies[id];continue;}
      a.armies[id]={...ar,id,orders:Armies.planState(s,ar,d=>d.clientId),divs:ar.divs.map(d=>s.divisions[d]?.clientId).filter(Boolean),
                    general:ar.general?ar.general.slice(k.length):null};
    }
  }
  for(const id of Object.keys(a.generals||{})){
    const g=s.generals[k+id];
    if(g)a.generals[id]={...g,id,army:g.army?g.army.slice(k.length):null};
  }
  if(a.ops)a.ops=s.armyOps.filter(o=>o.army.startsWith(k)).map(o=>({...o,id:o.id.slice(k.length),army:o.army.slice(k.length)}));
  return units;
}

// The headless world has no local winner to answer a conference dialog.
// Apply the normal NPC surrender threshold to occupation only. Permanent
// ownership and peace still come from the bot's campaign records.
function occupyDefeated(s, victim, winner) {
  if (Bot.isHuman(victim) || !Mil.atWar(s,victim,winner) || s.occupiedNPC[victim]) return;
  s.occupiedNPC[victim]=winner;
  s.countries[victim].isAI=false;
  Mil.clearCountry(s,victim);
  s.battles=s.battles.filter(b=>{
    if (b.atkOwner!==victim && b.defOwner!==victim) return true;
    for (const id of b.atk.concat(b.def)) {
      const d=s.divisions[id];
      if (d && d.battleId===b.id) {
        d.battleId=null;
        d.move=null;
        d.state='idle';
      }
    }
    return false;
  });
  const held=s.provIndex[victim];
  s.provIndex[victim]=[];
  for (const pi of held) {
    const p=s.provinces[pi];
    const to=p.owner===victim ? winner : p.owner;
    p.controller=to;
    (s.provIndex[to] ||= []).push(pi);
  }
  World._supKey=null;
}

// A Telegram order creates ordinary, editable map plans. Consume it once,
// so later manual commands in the app can replace it.
function telegramFront(s,k,record,order) {
  const {foe,mode,rest,armyId}=order;
  if(!Mil.atWar(s,k,foe))return;
  Armies.ensure(s);
  const army=record.army ||= {}, groups=army.armies ||= {};
  const active=Object.keys(groups).filter(id=>!armyId || id===armyId)
    .map(id=>s.armies[k+id]).filter(ar=>ar && ar.divs.length);
  const free=armyId ? [] : troops(s,k).filter(d=>!d.army);
  const total=active.reduce((n,ar)=>n+ar.divs.length,free.length);
  if(!total)return;
  const goal=World.provinceById[order.target], second=World.provinceById[order.restTarget];
  for(const [action,pid] of [[mode,order.target],[rest,order.restTarget]]){
    if(!action)continue;
    if(pid){
      const p=s.provinces[World.provinceById[pid]];
      if(!p || p.dmz || p.controller!==(action==='attack'?foe:k))return;
    }
    if((action==='attack' || action==='defend' && !pid) && !Armies.border(s,k,foe).line.length)return;
  }
  const portion=order.divisor ? Math.max(1,Math.floor(total/order.divisor)) :
    order.percent ? Math.max(1,Math.floor(total*order.percent/100)) : order.count || total;
  if(portion>total || ((rest || mode==='split') && portion===total))return;
  if(mode==='split' && (active.length+Number(!!free.length))!==1)return;
  function allocate(){
    let n=1;
    while(groups['tg'+n])n++;
    const id='tg'+n;
    groups[id]={};
    return {id:k+id,name:'Фронт '+n};
  }
  if(free.length){
    const ar={...allocate(),country:k,divs:free.map(d=>d.id),general:null,
              plans:[],executing:false,planning:0,mode:'balanced',doctrine:'none',hold:false,lock:0};
    s.armies[ar.id]=ar;
    for(const d of free)d.army=ar.id;
    active.unshift(ar);
  }
  function apply(ar,action,pi){
    if(!action || action==='split')return;
    Armies.deletePlans(s,ar.id);
    ar.hold=false;
    if(action==='stop')return;
    if(action==='move' || (action==='defend' && pi!=null)){
      Armies.garrison(s,ar.id,[pi]);
    }else{
      Armies.setBorder(s,ar.id,foe,action==='attack',null,pi);
    }
  }
  let remaining=portion;
  for(const ar of active){
    if(!remaining){ apply(ar,rest,second); continue; }
    if(remaining<ar.divs.length){
      const {id,name}=allocate();
      const part=Armies.split(s,ar.id,remaining,id,name);
      if(!part)return;
      apply(part,mode,goal);
      apply(ar,rest,second);
      remaining=0;
    }else{
      remaining-=ar.divs.length;
      apply(ar,mode,goal);
    }
  }
}

// Do not make peace here. Occupation stays visible until the shared settlement.
function ceaseFire(s,k){
  const c=s.countries[k];
  if(!c)return;
  c.isAI=false;
  for(const other of Object.keys(c.wars)) delete s.countries[other].wars[k];
  c.wars={};
  s.battles=s.battles.filter(b=>b.atkOwner!==k && b.defOwner!==k);
  for(const d of Object.values(s.divisions)){
    if(d.owner===k || (d.move && d.move.path.some(i=>s.provinces[i]?.controller===k))){
      d.move=d.landing=d.seaZone=null;d.state='idle';
    }
    if(d.battleId && !s.battles.some(b=>b.id===d.battleId)){d.battleId=null;d.state='idle';}
  }
}
function recordCombat(s){
  s.combatDays ||= {};
  for(const key of Object.keys(s.combatDays)){
    if(!Mil.atWar(s,...key.split('|')))delete s.combatDays[key];
  }
  for(const b of s.battles){
    for(const [a,d] of [[b.atkOwner,b.defOwner],[b.defOwner,b.atkOwner]]){
      const key=a+'|'+d;
      s.combatDays[key]=(s.combatDays[key]||0)+1;
    }
  }
}
function checkCapitulations(s,active,surrenders){
  for(const [k,c] of Object.entries(s.countries)){
    const enemies=Object.keys(c.wars||{});
    if(!enemies.length || (!active[k] && !enemies.some(e=>active[e])))continue;
    if(Peace.capitulation(s,k)<Peace.surrenderLimit(s,k))continue;
    const scores=Object.fromEntries(enemies.map(e=>[e,1+Math.floor(Math.sqrt(s.combatDays?.[e+'|'+k]||0))]));
    let lost=0;
    s.provinces.forEach((p,i)=>{
      if(p.owner===k && scores[p.controller]){
        scores[p.controller]+=Math.max(1,Math.round(Peace.vpWeight(s,i)));
        lost++;
      }
    });
    if(!lost)continue;
    surrenders[k]=scores;
    ceaseFire(s,k);
  }
}
function reinforce(s,requests){
  const counts={};
  for(const x of requests){
    const home=s.provIndex[x.to]?.find(i=>!s.provinces[i].dmz);
    if(home===undefined || s.countries[x.source]?.puppetOf!==x.to)continue;
    const units=troops(s,x.source).filter(d=>!d.battleId && !d.move && !d.landing).slice(0,x.count);
    counts[x.id]=units.length;
    for(const d of units){
      const ar=s.armies[d.army];
      if(ar)ar.divs=ar.divs.filter(id=>id!==d.id);
      d.army=d.commander=d.aplan=d.tplId=null;
      d.owner=x.to;d.clientId='tr'+x.id+'_'+d.id;
      if(!Mil.friendlyCtrl(s,x.to,s.provinces[d.prov].controller))d.prov=home;
    }
  }
  return counts;
}
function defend(s,k,foes){
  const units=troops(s,k);
  const hostile=new Set(foes.filter(f=>Mil.atWar(s,k,f)));
  if(!units.length || !hostile.size)return;
  const pressure={};
  for(const d of Object.values(s.divisions)){
    if(!d.dead && hostile.has(d.owner))pressure[d.prov]=(pressure[d.prov]||0)+1;
  }
  const lines=[];
  for(const pi of s.provIndex[k]||[]){
    if(s.provinces[pi].dmz)continue;
    const ns=World.provinces[pi].neighbors.filter(i=>hostile.has(s.provinces[i].controller));
    if(ns.length)lines.push({pi,need:1+ns.reduce((sum,i)=>sum+(pressure[i]||0),0),load:0});
  }
  const byIndex=new Map(lines.map(l=>[l.pi,l]));
  const pool=[];
  for(const d of units){
    if(d.battleId){
      const battle=s.battles.find(x=>x.id===d.battleId);
      const l=battle && byIndex.get(battle.prov);
      if(l && battle.defOwner===k)l.load++;
      continue;
    }
    d.landing=null;
    if(d.move && d.move.path.some(i=>!Mil.friendlyCtrl(s,k,s.provinces[i].controller))){
      d.move=d.seaZone=null;d.state='idle';
    }
    const l=byIndex.get(d.move?.path.at(-1)??d.prov);
    if(l && (d.move || l.load===0)){l.load++;continue;}
    if(!d.move)pool.push(d);
  }
  if(!lines.length)return;
  // A quiet border keeps a mobile reserve. Commit it when outnumbered.
  const reserve=lines.some(l=>l.need>units.length/2)?0:Math.min(pool.length,Math.floor(units.length*.15));
  pool.sort((x,y)=>Number(byIndex.has(y.prov))-Number(byIndex.has(x.prov)));
  for(const d of pool.slice(0,pool.length-reserve)){
    lines.sort((a,b)=>Number(!b.load)-Number(!a.load)||b.need/(1+b.load)-a.need/(1+a.load));
    for(const l of lines){
      if(l.pi===d.prov || Mil.orderMove(s,[d.id],l.pi,{friendlyOnly:true}).moved){l.load++;break;}
    }
  }
}
function startRevolts(s,input,surrenders){
  const revolts={};
  if(!Object.keys(input.rolls||{}).length)return revolts;
  const protectedLand=new Set(input.protected||[]);
  const occupied=new Set(s.battles.map(b=>b.prov));
  for(const d of Object.values(s.divisions))if(!d.dead)occupied.add(d.prov);
  for(const [k,{code,pick}] of Object.entries(input.rolls)){
    const c=s.countries[k];
    if(!c||c.dead||surrenders[k]||s.countries[code])continue;
    const home=s.provIndex[k].filter(i=>s.provinces[i].owner===k);
    const eligible=home.filter(i=>i!==c.capital&&!s.provinces[i].dmz&&!occupied.has(i)&&!protectedLand.has(World.provinces[i].id));
    if(home.length<2||!eligible.length)continue;
    const i=eligible[Math.floor(pick*eligible.length)],pid=World.provinces[i].id;
    Game.ensureReleased(s,{[code]:[pid]},{});
    const rebel=s.countries[code];
    rebel.name='Повстанцы · '+World.provinces[i].name;
    rebel.isAI=true;
    rebel.wars[k]=c.wars[code]=true;
    s.provinces[i].controller=s.provinces[i].owner=code;
    s.provIndex[k]=s.provIndex[k].filter(p=>p!==i);
    s.provIndex[code]=[i];
    Game.addDivision(s,code,'inf',i,true);
    revolts[k]={code,pid};
  }
  return revolts;
}
function simulate(input) {
  const {countries,armies,active,wars,territory,until,steps}=input;
  const annexed=input.annexed||{};
  window.players=active;
  Bot.state={rp:{preserved:input.preserved||{}},campaign:input.relations,annexed};
  const era=Game.getEra('y'+input.year);
  const seed=Object.keys(countries).find(k=>!annexed[k] && Game.eraHasCountry(era.id,k)) || 'USA';
  const s=input.previous ? JSON.parse(input.previous) : Game.createState(era.id, seed);
  Game.ensureReleased(s,input.relations?.released,annexed);
  if(annexed[s.player])s.player=seed;
  Game.set(s);
  s.imported ||= {};
  s.occupiedNPC ||= {};
  s.peaceConf=null;
  s.time=until-steps*86400000;
  s.armies={};s.generals={};s.armyOps=[];
  for(const c of Object.values(s.countries)){
    c.isAI=!active[c.code];
    c.wars={};
    c.puppetOf=input.subjects[c.code]||null;
  }
  // A gift can precede the first daily simulation. Import completed buildings
  // from the original owner before applying the new political borders.
  if(!input.previous){
    for(const pid of Object.keys(territory)){
      const p=s.provinces[World.provinceById[pid]];
      const saved=p && countries[p.owner]?.buildings?.[pid];
      if(saved){Object.assign(p.buildings,saved);Econ.restoreBuilt(p);}
    }
  }
  Mil.applyAnnexations(s,annexed,input.annexOrigins||{},territory);
  for(const [a,b] of wars) if(!annexed[a] && !annexed[b] && s.countries[a] && s.countries[b]){
    s.countries[a].wars[b]=true;s.countries[b].wars[a]=true;
  }
  for (const [k,winner] of Object.entries(s.occupiedNPC)) {
    if (active[k] || !Mil.atWar(s,k,winner)) delete s.occupiedNPC[k];
    else s.countries[k].isAI=false;
  }
  s.provIndex={};
  s.provinces.forEach((p,i)=>{
    const pid=World.provinces[i].id, to=annexed[territory[pid]]||territory[pid];
    if(to && s.countries[to] && p.owner!==to){
      if(p.controller!==to){p.groups=[];p.ships=0;p.seaOrder=null;p.shipMission=null;}
      p.controller=p.owner=to;
    }
    if(p.controller!==p.owner && !Mil.atWar(s,p.owner,p.controller))p.controller=p.owner;
    p.dmz=!!input.dmz[pid];
    (s.provIndex[p.controller] ||= []).push(i);
  });
  for(const k of Object.keys(s.countries))s.provIndex[k] ||= [];
  s.autofront=input.auto||{};
  const keys=Object.keys(countries).filter(k=>active[k] && !annexed[k] && s.countries[k]);
  for(const battle of s.battles.slice()){
    if(!Mil.atWar(s,battle.atkOwner,battle.defOwner))Mil.makePeace(s,battle.atkOwner,battle.defOwner);
  }
  s.battles = s.battles.filter(b => s.provinces[b.prov]?.controller===b.defOwner && !s.provinces[b.prov].dmz);
  // Old saves may retain battle flags after a conference or peace removed
  // the battle itself. Only actual participants should be locked in combat.
  const fighting=new Map();
  for(const b of s.battles) for(const id of b.atk.concat(b.def)) fighting.set(id,b.id);
  for(const d of Object.values(s.divisions)){
    d.battleId=fighting.get(d.id)||null;
    if(d.battleId)d.state='battle';
    else if(d.state==='battle')d.state=d.move?'moving':'idle';
  }
  if(input.relations)Dip.applyRelations(s,input.relations);
  for(const k of keys)restoreOrders(s,k,countries[k],armies[k]?.units);
  Mil.restorePorts(s);
  if(input.relations)Dip.applyRelations(s,input.relations);
  Game.applyIdentities(s,input.relations?.identities);
  for(const [k,level] of Object.entries(input.stability||{}))if(s.countries[k])s.countries[k].stability=level/100;
  const transferred=reinforce(s,input.reinforcement||[]);
  const frozen=new Set(input.frozen||[]),surrenders={};
  for(const k of frozen)ceaseFire(s,k);
  // Older saves and first-time imports can contain overfilled provinces.
  if (s.sharedSlots !== 2) {
    s.provinces.forEach(Econ.restoreBuilt);
    s.sharedSlots = 2;
  }
  // A treaty may have moved the border while the owner was offline.
  for(const d of Object.values(s.divisions)){
    const p=s.provinces[d.prov];
    if(!p || d.dead)continue;
    if(p.dmz || (p.controller!==d.owner &&
       !Mil.atWar(s,d.owner,p.controller) && !Mil.friendlyCtrl(s,d.owner,p.controller))){
      const home=(s.provIndex[d.owner]||[]).find(i=>!s.provinces[i].dmz);
      if(home!==undefined){d.prov=home; d.move=null; d.state='idle';d.seaZone=null;}
    }
  }
  for(const k of keys){
    const order=input.orders?.[k];
    if(!order)continue;
    for(const o of order.otherArmies||[])telegramFront(s,k,countries[k],o);
    telegramFront(s,k,countries[k],order);
  }
  // Only wars registered by the game master can start in multiplayer.
  Mil.declareWar=()=>false;
  const reports={};
  s.turnReport=(code,text)=>{
    if(!active[code])return;
    const counts=reports[code] ||= {};
    counts[text]=(counts[text]||0)+1;
  };
  const legacy=Peace.checkSurrender;
  Peace.start=Mil.annex=input.campaign?()=>{}:occupyDefeated;
  if(input.campaign)Peace.checkSurrender=()=>{};
  AI.resetRuntime();
  try{
    for(let n=0;n<steps;n++){
      for(const [k,foes] of Object.entries(s.autofront))if(!frozen.has(k))defend(s,k,foes);
      Tick.day(s);
      if(input.campaign){recordCombat(s);checkCapitulations(s,active,surrenders);}
    }
  }finally{Peace.checkSurrender=legacy;}
  delete s.turnReport;
  const revolts=startRevolts(s,input,surrenders);
  const positions={},control={},fleets={},manpower={};
  for(const k of Object.keys(s.countries))manpower[k]=0;
  for(const d of Object.values(s.divisions))if(!d.dead && d.owner in manpower)
    manpower[d.owner]+=Math.round(Mil.divMen(s,d)*(d.strength??1));
  s.provinces.forEach((p,i)=>{
    if(p.ships>0 && p.buildings.port>0)fleets[World.provinces[i].id]=[p.controller,p.ships,p.shipMission,p.buildings.port,p.seaOrder||null,p.groups||[]];
  });
  for(const k of keys)positions[k]=exportPlayer(s,k,countries[k],until);
  s.provinces.forEach((p,i)=>{if(p.controller!==p.owner)control[World.provinces[i].id]=p.controller;});
  // Only countries currently involved in wars need extra map data.
  const npc={};
  for(const {code} of Object.values(revolts))npc[code]={units:exportUnits(s,code)};
  for (const k of new Set(wars.flat())) {
    if (!active[k] && !annexed[k] && s.countries[k]) npc[k]={units:exportUnits(s,k)};
  }
  const clientIds=ids=>ids.map(id=>s.divisions[id]?.clientId).filter(Boolean);
  const battles=s.battles.map(({resume,...b})=>({...b,atk:clientIds(b.atk),def:clientIds(b.def)}));
  return {reports,revolts,surrenders,transferred,fleets,manpower,previous:JSON.stringify(s),countries,positions,control,npc,battles,day:s.day};
}
