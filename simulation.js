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
  World.seaZoneOf=new Int16Array(World.W*World.H).fill(-1);
  for (const z of World.seaZones) for(const cell of z.cells) {
    const x=(cell%World.seaGrid[0])*World.seaCell;
    const y=Math.floor(cell/World.seaGrid[0])*World.seaCell;
    for(let b=y;b<Math.min(y+World.seaCell,World.H);b++)
      World.seaZoneOf.fill(z.id,b*World.W+x,b*World.W+Math.min(World.W,x+World.seaCell));
  }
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
  for(const name of Object.keys(data)){
    if(name in c && !['code','wars','dead','isAI','faction','money','gdp','population','stability'].includes(name)
       && Object.hasOwn(c,name)) c[name]=data[name];
  }
  c.isAI=false;
  for(const [pid,buildings] of Object.entries(record.buildings||{})){
    const p=s.provinces[World.provinceById[pid]];
    if(p && p.owner===k) p.buildings=buildings;
  }
  const old=troops(s,k), ids={}, first=!s.imported[k];
  const indexed=new Map(old.map(d=>[d.clientId||d.id,d]));
  const used=new Set();
  if(units) units.forEach((u,i)=>{
    const pi=World.provinceById[u.p];
    if(pi===undefined || !UNIT_TYPES[u.t])return;
    const local=u.id || (a.divisionIds||[])[i] || ('slot'+i);
    let d=indexed.get(local);
    if(!d && first && !used.has(old[i])) d=old[i];
    if(!d || used.has(d)) d=Game.addDivision(s,k,u.t,pi,true);
    d.clientId=local;
    used.add(d);
    ids[local]=d.id;
    if(a.divisionIds?.[i]) ids[a.divisionIds[i]]=d.id;
    if(d.state==='battle')return;
    if(first || !indexed.has(local)){
      d.prov=pi;
      d.strength=u.st??1;
      d.type=u.t;
    }
    if(u.tplId)d.tplId=u.tplId;
    const target=World.provinceById[u.m];
    if(target===undefined || target===d.prov){
      d.move=null; d.state='idle'; d.seaZone=null;
    }else if(!d.move || d.move.path.at(-1)!==target){
      Mil.orderMove(s,[d.id],target,{sea:u.sea,air:u.air});
      if(first && d.move && u.progress)d.move.progress=u.progress*d.move.total;
    }
  });
  if(units) for(const d of old) if(!used.has(d) && d.state!=='battle') delete s.divisions[d.id];
  for(const d of troops(s,k)){
    ids[d.clientId||d.id]=d.id;
    d.army=null;
  }
  for(const [id,g] of Object.entries(a.generals||{})){
    s.generals[k+id]={...g,id:k+id,army:g.army?k+g.army:null};
  }
  for(const [id,ar] of Object.entries(a.armies||{})){
    const divs=(ar.divs||[]).map(d=>ids[d]).filter(Boolean);
    s.armies[k+id]={...ar,id:k+id,country:k,divs,general:ar.general?k+ar.general:null};
    for(const did of divs)s.divisions[did].army=k+id;
  }
  for(const op of a.ops||[])s.armyOps.push({...op,id:k+op.id,army:k+op.army});
  if(units)s.imported[k]=true;
}

function exportPlayer(s,k,record,until){
  const c=s.countries[k], data=record.country, a=record.army||{};
  for(const key of Object.keys(data)) if(Object.hasOwn(c,key) && !key.startsWith('_')) data[key]=c[key];
  data.simulatedUntil=until;
  const buildings={};
  s.provinces.forEach((p,i)=>{if(p.owner===k)buildings[World.provinces[i].id]=p.buildings;});
  record.buildings=buildings;
  const units=troops(s,k).map(d=>{
    if(!d.clientId)d.clientId='srv'+d.id;
    const u={id:d.clientId,p:World.provinces[d.prov].id,t:d.type,st:d.strength};
    if(d.tplId)u.tplId=d.tplId;
    if(d.move && d.move.path.length){
      u.m=World.provinces[d.move.path.at(-1)].id;
      u.progress=d.move.progress/Math.max(0.001,d.move.total);
      u.air=!!d.move.air;u.sea=!!d.move.sea;
    }
    return u;
  });
  if(a.armies){
    a.divisionIds=units.map(u=>u.id);
    for(const id of Object.keys(a.armies)){
      const ar=s.armies[k+id];
      if(!ar){delete a.armies[id];continue;}
      a.armies[id]={...ar,id,divs:ar.divs.map(d=>s.divisions[d]?.clientId).filter(Boolean),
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

function simulate(input) {
  const {countries,armies,active,wars,territory,until,steps}=input;
  window.players=active;
  const era=Game.getEra('y'+input.year);
  const seed=Object.keys(countries).find(k=>Game.eraHasCountry(era.id,k)) || 'USA';
  const s=input.previous ? JSON.parse(input.previous) : Game.createState(era.id, seed);
  Game.set(s);
  s.imported ||= {};
  s.time=until-steps*86400000;
  s.armies={};s.generals={};s.armyOps=[];
  for(const c of Object.values(s.countries)){
    c.isAI=!active[c.code];
    c.wars={};
    c.puppetOf=input.subjects[c.code]||null;
  }
  for(const [a,b] of wars) if(s.countries[a] && s.countries[b]){
    s.countries[a].wars[b]=true;s.countries[b].wars[a]=true;
  }
  s.provIndex={};
  s.provinces.forEach((p,i)=>{
    const pid=World.provinces[i].id, to=territory[pid];
    if(to && s.countries[to] && p.owner!==to) p.controller=p.owner=to;
    if(p.controller!==p.owner && !Mil.atWar(s,p.owner,p.controller))p.controller=p.owner;
    if(input.dmz[pid])p.dmz=true;
    (s.provIndex[p.controller] ||= []).push(i);
  });
  for(const k of Object.keys(s.countries))s.provIndex[k] ||= [];
  const keys=Object.keys(countries).filter(k=>active[k] && s.countries[k]);
  for(const battle of s.battles.slice()){
    if(!Mil.atWar(s,battle.atkOwner,battle.defOwner))Mil.makePeace(s,battle.atkOwner,battle.defOwner);
  }
  for(const k of keys)restoreOrders(s,k,countries[k],armies[k]?.units);
  // A treaty may have moved the border while the owner was offline.
  for(const d of Object.values(s.divisions)){
    const p=s.provinces[d.prov];
    if(!p || d.dead)continue;
    if(p.dmz || (territory[World.provinces[d.prov].id] && p.controller!==d.owner &&
       !Mil.atWar(s,d.owner,p.controller) && !Mil.friendlyCtrl(s,d.owner,p.controller))){
      const home=(s.provIndex[d.owner]||[]).find(i=>!s.provinces[i].dmz);
      if(home!==undefined){d.prov=home; d.move=null; d.state='idle';d.seaZone=null;}
    }
  }
  // Only wars registered by the game master can start in multiplayer.
  Mil.declareWar=()=>false;
  AI.resetRuntime();
  for(let n=0;n<steps;n++) Tick.day(s);
  const positions={},control={};
  for(const k of keys)positions[k]=exportPlayer(s,k,countries[k],until);
  s.provinces.forEach((p,i)=>{if(p.controller!==p.owner)control[World.provinces[i].id]=p.controller;});
  return {previous:JSON.stringify(s),countries,positions,control,day:s.day};
}
