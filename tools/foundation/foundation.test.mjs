import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {world,system,Properties,Player,GameMode,ItemStack,ItemTypes,BlockPermutation,registerFixturePack,registerFixtureItem} from '@minecraft/server';
import {ExtensionRegistry,CAPABILITIES} from '../../runtime/BP/scripts/core/registry.js';
import {FLUIDS} from '../../runtime/BP/scripts/data/fluids.js';
import {BUILTIN_RECIPES} from '../../runtime/BP/scripts/data/recipes.js';
import {SHAKER_RECIPES} from '../../runtime/BP/scripts/data/mixology.js';
import {externalDrink} from '../../runtime/BP/scripts/core/extension-content.js';
import {barCabinetItem,barCabinetPut,barCabinetTake,barCabinetVisualPose} from '../../runtime/BP/scripts/core/bar-cabinet.js';
import {cellarCabinetItem,cellarCabinetSlot,cellarCabinetVisualPose} from '../../runtime/BP/scripts/core/cellar-cabinet.js';
import {ExtensionCabinetStore,emptyExtensionStorage,migrateLegacyCabinet} from '../../runtime/BP/scripts/core/extension-storage.js';
import {normalizeFoundation,migrateLegacyEffects} from '../../runtime/BP/scripts/core/extension-foundation.js';
import {createExtensionFurniture} from '../../runtime/BP/scripts/bedrock/extension-furniture.js';
import {installFoundationBridge} from '../../runtime/BP/scripts/bedrock/foundation-bridge.js';
import {installJavaItemUseOnEvents} from '../../runtime/BP/scripts/bedrock/java-placement-router.js';
import {handSnapshot} from '../../runtime/BP/scripts/bedrock/transactions.js';
import {naturalBreak} from '../../runtime/BP/scripts/bedrock/natural-break.js';
import {CUSTOM_STATUS_KEY,readStatus,activeStatus,addStatus,advanceStatus} from '../../runtime/BP/scripts/core/custom-effects.js';
import {applyCustomEffect,installCustomEffects,importExternalEffects,statusNow,clearCustomEffects,CUSTOM_TEST,tickCustomEffects,tickExternalLivingEffects,effectSnapshotEntities} from '../../runtime/BP/scripts/bedrock/custom-effects.js';
import {packetsFor} from '../../sdk/protocol.js';
import {ExtensionTransport} from '../../runtime/BP/scripts/core/transport.js';
import {registerTavernExtension} from '../../sdk/tavern-extension-client.js';
import {createFoundationClient,readTavernEffects} from '../../sdk/tavern-foundation-client.js';

// Paired World Liquor checkout (CI: sibling ../liquor at SENLUO_WORLD_LIQUOR_REF). Relative paths are resolved so file URLs stay valid.
const liquor=(process.env.LIQUOR_SOURCE?path.resolve(process.env.LIQUOR_SOURCE):fileURLToPath(new URL('../../../liquor/',import.meta.url))).replace(/\/?$/,'/');
assert.ok(fs.existsSync(liquor+'runtime/BP/scripts/payload.js'),'LIQUOR_SOURCE must select the pinned World Liquor checkout: '+liquor);
registerFixturePack(liquor);
const {payload}=await import(new URL('runtime/BP/scripts/payload.js','file://'+liquor));
const {withFoundation}=await import(new URL('runtime/BP/scripts/foundation.js','file://'+liquor));
const bundle=withFoundation(payload),NS=payload.source,KT='kaleidoscope_tavern';
const registry=new ExtensionRegistry({recipes:[...BUILTIN_RECIPES,...SHAKER_RECIPES],fluids:FLUIDS,itemExists:()=>true});
registry.install(bundle);
const host=createExtensionFurniture(registry);host.install();installJavaItemUseOnEvents();installCustomEffects();
const bus=installFoundationBridge(registry,host);
const d=world.getDimension('overworld');let serial=0;let players=[];world.getAllPlayers=()=>players;
const makePlayer=()=>{const p=new Player('foundation-'+(++serial),d);players.push(p);return p;};
const def=(wood='oak',kind='bar_cabinet')=>registry.furniture(NS+':'+wood+'_'+kind);
const compact=payload.content.find(x=>x.kind==='bottle'&&x.compact),regular=payload.content.find(x=>x.kind==='bottle'&&!x.compact);
const legacy=(definition,item=null)=>JSON.stringify({type:definition.block,slots:definition.kind==='bar_cabinet'?[item,null]:[item,...Array(8).fill(null)],single:false,input:[],fluid:null,recipe:null,remaining:0,output:0});
const createBlock=(definition=def(),item=null)=>{const position={x:++serial*3,y:2,z:0},block=d.getBlock(position);block.setPermutation(BlockPermutation.resolve(definition.block,{[definition.facing]:0,[definition.connection]:'single'}));host.importSnapshot({source:NS,type:definition.block,dimension:d.id,position,raw:legacy(definition,item)});return block;};
const near=(p,b)=>{p.location={...b.location,z:b.location.z-1};};
const act=(p,b,point={x:.8,y:.8,z:0})=>host.interact({player:p,block:b,held:handSnapshot(p),face:'north',faceLocation:point,revision:host.load(b).old?.revision??-1});

test('idle effect snapshots stop after one clear while active changes and failed sends remain live',()=>{
 const previousPlayers=players,p=makePlayer(),sent=[],send=system.sendScriptEvent,warn=console.warn;
 players=[p];let failNext=false;
 system.sendScriptEvent=(id,message)=>{
  if(id===KT+':effect_snapshot'){
   const row=JSON.parse(message);
   if(row.entity===p.id&&row.source===NS){
    if(failNext){failNext=false;throw Error('temporary delivery failure');}
    sent.push(row);
   }
  }
  return send.call(system,id,message);
 };
 console.warn=()=>{};
 try{
  bus.publish();assert.equal(sent.length,1);assert.deepEqual(sent[0].rows,[]);
  for(let i=0;i<20;i++){system.currentTick+=5;bus.publish();}
  assert.equal(sent.length,1,'100 idle ticks must not broadcast empty heartbeats');
  applyCustomEffect(p,{effect:NS+':double_damage',duration:10,amplifier:0});
  bus.publish();assert.equal(sent.length,2);assert.equal(sent.at(-1).rows[0].ticks,200);
  system.currentTick+=5;bus.publish();assert.equal(sent.length,3);assert.equal(sent.at(-1).rows[0].ticks,195);
  clearCustomEffects(p);failNext=true;bus.publish();assert.equal(sent.length,3);
  system.currentTick+=5;bus.publish();assert.equal(sent.length,4,'failed clear must retry before becoming cached');assert.deepEqual(sent.at(-1).rows,[]);
  for(let i=0;i<20;i++){system.currentTick+=5;bus.publish();}
  assert.equal(sent.length,4,'successful clear suppresses later idle heartbeats');
  players=[];bus.publish();assert.equal(sent.length,4,'unloading an already cleared recipient adds no second revoke');
 }finally{system.sendScriptEvent=send;console.warn=warn;players=previousPlayers;}
});

test('a same-ID reconnect between publishes receives a fresh empty snapshot without clearing idle peers',()=>{
 const previousPlayers=players,leaving=makePlayer(),peer=makePlayer(),sent=[],send=system.sendScriptEvent;
 players=[leaving,peer];
 system.sendScriptEvent=(id,message)=>{
  if(id===KT+':effect_snapshot'){const row=JSON.parse(message);if(row.source===NS&&[leaving.id,peer.id].includes(row.entity))sent.push(row);}
  return send.call(system,id,message);
 };
 const count=p=>sent.filter(row=>row.entity===p.id).length;
 try{
  bus.publish();assert.equal(count(leaving),1);assert.equal(count(peer),1);
  world.afterEvents.playerSpawn.emit({player:peer,initialSpawn:false});
  system.currentTick+=5;bus.publish();assert.equal(sent.length,2,'ordinary respawn retains same-session idle deduplication');
  players=[peer];world.afterEvents.playerLeave.emit({playerId:leaving.id});
  const returned=new Player(leaving.id,d);players=[returned,peer];
  world.afterEvents.playerSpawn.emit({player:returned,initialSpawn:true});
  system.currentTick+=5;bus.publish();
  assert.equal(count(returned),2,'leave/rejoin with no intermediate publish needs the new session clear');
  assert.deepEqual(sent.at(-1).rows,[]);assert.equal(count(peer),1);
  system.currentTick+=5;bus.publish();assert.equal(count(returned),2);
  const fresh=new Player(leaving.id,d);players=[fresh,peer];
  world.afterEvents.playerSpawn.emit({player:fresh,initialSpawn:true});
  system.currentTick+=5;bus.publish();
  assert.equal(count(fresh),3,'initialSpawn independently resets a recipient session');assert.equal(count(peer),1);
 }finally{system.sendScriptEvent=send;players=previousPlayers;}
});

// Independent storage namespaces: wrappers share physical entities/inventory but NOT DP.
function packWorld(){
 const pack=new Properties(),scoped=new Map();
 const wrap=p=>{if(!p?.getDynamicProperty)return p;if(!scoped.has(p.id)){const dp=new Properties(),proxy=Object.create(p);proxy.getDynamicProperty=dp.getDynamicProperty.bind(dp);proxy.setDynamicProperty=dp.setDynamicProperty.bind(dp);proxy.packProperties=dp;scoped.set(p.id,proxy);}return scoped.get(p.id);};
 pack.getDimension=world.getDimension;pack.getAllPlayers=()=>players.map(wrap);pack.getEntity=id=>wrap(world.getEntity(id));
 pack.afterEvents=Object.fromEntries(Object.entries(world.afterEvents).map(([name,signal])=>[name,{subscribe(fn){signal.subscribe(e=>{const row={...e};for(const key of ['source','player','deadEntity'])if(row[key])row[key]=wrap(row[key]);fn(row);});}}]));
 return {pack,wrap};
}

test('foundation contract: existing cabinets, optional lamps and declared effects',()=>{
 const highball=bundle.content.some(row=>row.item==='kaleidoscope_world_liquor:highball');assert.equal(bundle.furniture.filter(row=>row.kind!=='pendant_lamp').length,10);assert.equal(bundle.furniture.length,10+(payload.furniture??[]).length);assert.equal(bundle.effects.length,highball?20:19);assert.equal(bundle.effects.filter(x=>x.mode==='timed').length,highball?16:15);
 assert(CAPABILITIES.includes('furniture_storage'));assert.deepEqual(bundle.recipes,payload.recipes);assert.deepEqual(bundle.pages,payload.pages);
});
for(const mutate of [b=>b.furniture.push(b.furniture[0]),b=>b.furniture[0].block='alien:chest',b=>b.effects[0].mode='unknown',b=>b.requires.push('unknown_capability')])test('invalid foundation replacement is atomic: '+mutate.toString(),()=>{
 const original=registry.extensions.get(NS),b=structuredClone(bundle);mutate(b);assert.throws(()=>registry.install(b));assert.equal(registry.extensions.get(NS),original);assert.equal(registry.allFurniture().length,10);
});
test('third addon bottles use the same dynamic classifier for base and external cabinets',()=>{
 const items=Array.from({length:6},(_,i)=>'foundation_fixture:drink_q'+(i+1));items.forEach(id=>registerFixtureItem(id));
 registry.install({api:1,source:'foundation_fixture',version:'1.0.0',content:[{kind:'bottle',base:'foundation_fixture:drink',block:'foundation_fixture:bottle_drink',items,maxCount:4,compact:true,visualKind:1500,effects:Array.from({length:6},()=>[]),visuals:{bar_cabinet_bottle_visual:'foundation_fixture:bar_visual',cellar_cabinet_bottle_visual:'foundation_fixture:cellar_visual'}}]});
 const id=items[5];assert.equal(barCabinetItem(id).item,id);assert.equal(cellarCabinetItem(id).item,id);
 const b=createBlock(def(),id);const entities=d.getEntities({type:'foundation_fixture:bar_visual'});assert(entities.some(e=>e.getProperty(KT+':storage_kind')===1500));assert.equal(host.load(b).state.left,id);
});
for(const definition of bundle.furniture.filter(row=>row.kind!=='pendant_lamp'))test('legacy storage exact quality, type and layout: '+definition.block,()=>{
 const item=(definition.kind==='bar_cabinet'?regular:compact).items[5],raw=legacy(definition,item),backend=new Properties(),store=new ExtensionCabinetStore(backend,definition,d.id,{x:1,y:2,z:3});
 const before=backend.dp.size;assert.equal(store.load(store.key),undefined);assert.equal(backend.dp.size,before);
 store.importLegacy(raw);const row=store.load(store.key);assert.equal(definition.kind==='bar_cabinet'?row.left:row.slots[0],item);assert.equal(row.type,definition.block);
 const saved=store.raw(store.key);store.importLegacy(raw);assert.equal(store.raw(store.key),saved);
 assert.throws(()=>store.importLegacy(legacy(definition,compact.items[0])),/LEGACY_STORAGE_CHANGED/);
});
for(const definition of bundle.furniture.filter(row=>row.kind!=='pendant_lamp'))for(const destroy of [false,true])test('native items override stale external index '+definition.block+' destroy='+destroy,()=>{
 const p=makePlayer(),b=createBlock(definition),at={...b.location};near(p,b);
 const id=(definition.kind==='bar_cabinet'?regular:compact).items[3],original=new ItemStack(id);original.nameTag='retained original';original.setLore(['foreign metadata']);p.inventory.setItem(0,original);act(p,b);
 const ctx=host.load(b),state=JSON.parse(ctx.store.raw(ctx.store.key)),receipt=state.migrationDigest;
 if(state.slots)state.slots=state.slots.map(()=>null);else{state.left=null;state.right=null;state.single=false;}
 world.setDynamicProperty(ctx.store.key,JSON.stringify(state));const raw=world.getDynamicProperty(ctx.store.key);
 assert.equal(definition.kind==='bar_cabinet'?host.load(b).state.left:host.load(b).state.slots[0],id);assert.equal(world.getDynamicProperty(ctx.store.key),raw,'projection must not write');
 if(destroy){const permutation=b.permutation;b.setType('minecraft:air');naturalBreak({block:b,brokenBlockPermutation:permutation},{params:{storage:true}});}
 else act(p,b);
 const transferred=destroy?d.getEntities({type:'minecraft:item',location:at,maxDistance:2}).find(e=>e.itemStack.typeId===id)?.itemStack:p.inventory.getItem(0);
 assert.equal(transferred?.typeId,id);assert.equal(transferred.nameTag,original.nameTag);assert.deepEqual(transferred.getLore(),original.getLore());assert.equal(transferred.amount,1);
 assert.equal(world.getDynamicProperty('kt:native_items/'+ctx.store.key),undefined);assert.equal(JSON.parse(world.getDynamicProperty(ctx.store.key)).migrationDigest,receipt);
});
for(const raw of ['{broken',JSON.stringify({type:'alien:chest',slots:[null,null]}),JSON.stringify({type:def().block,slots:['unknown:item',null]}),JSON.stringify({type:def().block,slots:[null,null],input:['minecraft:apple']})])test('reject and preserve corrupt legacy: '+raw.slice(0,45),()=>{
 const backend=new Properties(),store=new ExtensionCabinetStore(backend,def(),d.id,{x:2,y:2,z:2});assert.throws(()=>store.importLegacy(raw));assert.equal(store.raw(store.key),undefined);
});
test('legacy receipt and tombstone prevent refill after withdrawal/recovery',()=>{
 const backend=new Properties(),store=new ExtensionCabinetStore(backend,def(),d.id,{x:3,y:2,z:2}),raw=legacy(def(),regular.items[3]);store.importLegacy(raw);
 const old=store.load(store.key),next=barCabinetTake(old,true).state;store.save(store.key,next,old.revision);store.importLegacy(raw);assert.equal(store.load(store.key).left,null);
 store.save(store.key,undefined,next.revision);const tombstone=store.raw(store.key);store.importLegacy(raw);assert.equal(store.raw(store.key),tombstone);assert.equal(store.load(store.key),undefined);
});
test('storage write failure rolls back receipt and leaves import retryable',()=>{
 const backend=new Properties(),store=new ExtensionCabinetStore(backend,def(),d.id,{x:4,y:2,z:2});backend.failSet=true;assert.throws(()=>store.importLegacy(legacy(def(),regular.items[3])));assert.equal(store.raw(store.key),undefined);store.importLegacy(legacy(def(),regular.items[3]));assert(store.load(store.key));
});
for(let facing=0;facing<4;facing++)test('cellar edge coordinates stay in slots 0..8, facing '+facing,()=>{
 const face=['north','east','south','west'][facing];for(const x of [0,1/3,.5,2/3,1])for(const y of [0,1/3,.5,2/3,1])for(const z of [0,1]){const slot=cellarCabinetSlot(facing,face,{x,y,z});assert(slot>=0&&slot<9);}assert.equal(cellarCabinetSlot(facing,'up',{x:1,y:1,z:1}),-1);
});
test('bar special single-bottle layout retains Java shared rule',()=>{
 const row=emptyExtensionStorage(def()),tx=barCabinetPut(row,false,KT+':brandy_q6');assert(tx.state.single);assert.equal(tx.state.left,KT+':brandy_q6');assert.equal(barCabinetPut(tx.state,true,regular.items[0]).changed,false);
});
test('shared transaction takes one item and returns exact quality',()=>{
 const p=makePlayer(),b=createBlock();near(p,b);p.inventory.setItem(0,new ItemStack(regular.items[5],2));assert(act(p,b));assert.equal(p.inventory.getItem(0).amount,1);assert.equal(host.load(b).state.left,regular.items[5]);p.inventory.setItem(0,undefined);assert(act(p,b));assert.equal(p.inventory.getItem(0).typeId,regular.items[5]);assert.equal(host.load(b).state.left,null);
});
test('full inventory rejects direct recovery transaction without deleting storage',()=>{
 const p=makePlayer(),b=createBlock(def(),regular.items[5]);near(p,b);for(let i=0;i<36;i++)p.inventory.setItem(i,new ItemStack('minecraft:stone',64));
 const ctx=host.load(b),before=ctx.store.raw(ctx.store.key);assert.throws(()=>host.recover({player:p,block:b,revision:ctx.old.revision}));assert.equal(ctx.store.raw(ctx.store.key),before);assert.equal(b.typeId,def().block);
});
test('metadata-bearing cabinet input round-trips natively, not flattened',()=>{
 const p=makePlayer(),b=createBlock();near(p,b);const item=new ItemStack(regular.items[0]);item.nameTag='keep';item.setLore(['saved lore']);p.inventory.setItem(0,item);
 assert(act(p,b));assert.equal(p.inventory.getItem(0),undefined);assert(act(p,b));const received=p.inventory.getItem(0);
 assert.equal(received.typeId,item.typeId);assert.equal(received.nameTag,item.nameTag);assert.deepEqual(received.meta,item.meta);assert.equal(received.amount,1);assert.equal(host.load(b).state.left,null);
});
test('injected inventory write failure restores both slots and storage',()=>{
 const p=makePlayer(),b=createBlock();near(p,b);p.inventory.setItem(0,new ItemStack(regular.items[0],2));const ctx=host.load(b),before=ctx.store.raw(ctx.store.key);p.inventory.failAt=p.inventory.writes;assert.throws(()=>act(p,b));assert.equal(p.inventory.getItem(0).amount,2);assert.equal(ctx.store.raw(ctx.store.key),before);
});
test('injected state save failure restores inventory',()=>{
 const p=makePlayer(),b=createBlock();near(p,b);p.inventory.setItem(0,new ItemStack(regular.items[0],2));world.failSet=true;assert.throws(()=>act(p,b));assert.equal(p.inventory.getItem(0).amount,2);assert.equal(host.load(b).state.left,null);
});
test('stale revision prevents two players taking the same bottle',()=>{
 const p=makePlayer(),q=makePlayer(),b=createBlock(def(),regular.items[0]);near(p,b);near(q,b);const revision=host.load(b).state.revision;act(p,b);assert.throws(()=>host.interact({player:q,block:b,face:'north',faceLocation:{x:.8,y:.8,z:0},revision}),/STATE_CONFLICT/);assert.equal(q.inventory.getItem(0),undefined);
});
test('queued input: switching slot aborts without consuming either item',()=>{
 const p=makePlayer(),b=createBlock();near(p,b);p.inventory.setItem(0,new ItemStack(regular.items[0]));p.inventory.setItem(1,new ItemStack(regular.items[1]));const ev={player:p,block:b,itemStack:p.inventory.getItem(0),blockFace:'north',faceLocation:{x:.8,y:.8,z:0},isFirstEvent:true,cancel:false};world.beforeEvents.playerInteractWithBlock.emit(ev);assert(ev.cancel);p.selectedSlotIndex=1;system.advance(1);assert.equal(host.load(b).state.left,null);assert(p.inventory.getItem(0));assert(p.inventory.getItem(1));
});
test('unloaded anchor is retained; confirmed air removes new helper',()=>{
 const b=createBlock(def(),regular.items[0]),entity=d.getEntities({type:NS+':bar_cabinet_bottle_visual',location:b.location,maxDistance:2})[0];assert(entity);const key=b.location.x+'_'+b.location.y+'_'+b.location.z;d.unloaded.add(key);system.advance(20);assert(!entity.removed);d.unloaded.delete(key);b.setType('minecraft:air');system.advance(20);assert(entity.removed);
});
test('protected break uses shared drop recovery rather than a second addon transaction',()=>{
 const p=makePlayer(),b=createBlock(def(),regular.items[3]);near(p,b);const at={...b.location};const ev={player:p,block:b,cancel:false};world.beforeEvents.playerBreakBlock.emit(ev);assert(ev.cancel);system.advance(1);assert(b.isAir);const items=d.getEntities({type:'minecraft:item',location:at,maxDistance:2}).map(e=>e.itemStack.typeId);assert(items.includes(regular.items[3]));assert(items.includes(def().block));
});
test('creative protected break does not invent survival inventory returns',()=>{
 const p=makePlayer();p.mode=GameMode.Creative;const b=createBlock(def(),regular.items[2]);near(p,b);world.beforeEvents.playerBreakBlock.emit({player:p,block:b,cancel:false});system.advance(1);assert(b.isAir);assert.equal(p.inventory.getItem(0),undefined);
});
test('old host lacking foundation capability is refused by SDK',()=>{
 const sent=[],callbacks=[];const s={afterEvents:{scriptEventReceive:{subscribe:f=>callbacks.push(f),unsubscribe(){}}},run:f=>f(),sendScriptEvent:(...x)=>sent.push(x)};
 registerTavernExtension(s,bundle,{log:()=>{}});callbacks[0]({id:KT+':api_ready',sourceType:'Server',message:JSON.stringify({api:1,capabilities:['shaker_recipes','external_shaker_inputs','native_potion_inputs']})});assert.equal(sent.length,1);assert.equal(sent[0][0],KT+':api_ping');
});
function isolatedFoundationClient(pack){
 let receive;const intervals=[],sent=[],logs=[];
 const deferred=[],clock={get currentTick(){return system.currentTick;},afterEvents:{scriptEventReceive:{subscribe(fn){receive=fn;}}},run(fn){deferred.push(fn);},runInterval(fn,ticks){intervals.push({fn,ticks});},sendScriptEvent(id,message){sent.push({id,message});}};
 const client=createFoundationClient(clock,pack,bundle,()=>true,{log:message=>logs.push(message)});
 return {client,sent,logs,receive:event=>receive(event),pump:()=>intervals.find(row=>row.ticks===1).fn(),flush:()=>{for(const fn of deferred.splice(0))fn();}};
}
test('foundation listener rejects unrelated channels before reading or parsing their payload',()=>{
 const {pack}=packWorld(),fixture=isolatedFoundationClient(pack);let reads=0,parses=0;
 const parse=JSON.parse;JSON.parse=(...args)=>{parses++;return parse(...args);};
 try{
  for(const id of ['extension_begin','extension_chunk','extension_commit','api_ready','foundation_chunk','unknown']){
   fixture.receive({id:KT+':'+id,sourceType:'Server',get message(){reads++;throw Error('unrelated payload read');}});
   fixture.receive({id:KT+':'+id,sourceType:'Server',message:'{malformed'});
  }
 }finally{JSON.parse=parse;}
 assert.equal(reads,0);assert.equal(parses,0);assert.deepEqual(fixture.logs,[]);assert.deepEqual(fixture.sent,[]);
});
test('foundation ID filtering preserves cabinet request, matching ACK and effect snapshot',()=>{
 const {pack}=packWorld(),fixture=isolatedFoundationClient(pack),position={x:++serial*3,y:2,z:0},b=d.getBlock(position);b.setType(def().block);
 const store=new ExtensionCabinetStore(world,def(),d.id,position),raw=legacy(def(),regular.items[4]);pack.setDynamicProperty(store.legacy,raw);
 const receive=(id,row)=>fixture.receive({id:KT+':'+id,sourceType:'Server',message:JSON.stringify({source:NS,...row})});
 receive('foundation_request',{kind:'cabinet',type:def().block,dimension:d.id,position});
 fixture.pump();
 const begin=fixture.sent.find(row=>row.id===KT+':foundation_begin');assert(begin,'request queues the original owner snapshot');
 const {revision}=JSON.parse(begin.message);assert.equal(pack.getDynamicProperty(store.legacy),raw);
 receive('foundation_ack',{revision:'wrong',ok:true});assert.equal(pack.getDynamicProperty(store.legacy),raw);
 receive('foundation_ack',{revision,ok:true});assert.equal(pack.getDynamicProperty(store.legacy),undefined,'only matching successful ACK clears the retained owner copy');
 const entity={id:'filter-snapshot-'+(++serial)};
 receive('effect_snapshot',{entity:entity.id,sequence:system.currentTick,parts:1,part:0,rows:[{id:NS+':double_damage',ticks:200,amplifier:1}]});
 assert.deepEqual(fixture.client.read(entity).double_damage,{id:NS+':double_damage',ticks:200,amplifier:1});
 fixture.receive({id:KT+':effect_snapshot',sourceType:'Entity',get message(){throw Error('non-server payload read');}});
 fixture.receive({id:KT+':effect_snapshot',sourceType:'Server',message:'{malformed'});assert.equal(fixture.logs.length,1,'malformed handled channel still reports its existing error');
});
test('cross-pack handoff: only addon sees legacy; host commits, ACK then removes owner copy',()=>{
 const {pack}=packWorld(),client=createFoundationClient(system,pack,bundle,()=>true),position={x:++serial*3,y:2,z:0},b=d.getBlock(position);b.setType(def().block);const store=new ExtensionCabinetStore(world,def(),d.id,position),raw=legacy(def(),regular.items[4]);pack.setDynamicProperty(store.legacy,raw);assert.equal(world.getDynamicProperty(store.legacy),undefined);
 client.cabinet({type:def().block,dimension:d.id,position});assert.equal(pack.getDynamicProperty(store.legacy),raw);system.advance(15);assert.equal(store.load(store.key).left,regular.items[4]);assert.equal(pack.getDynamicProperty(store.legacy),undefined);
});
test('cross-pack corrupt snapshot keeps owner data and blocks normal interaction',()=>{
 const {pack}=packWorld(),client=createFoundationClient(system,pack,bundle,()=>true,{log:()=>{}}),position={x:++serial*3,y:2,z:0},b=d.getBlock(position);b.setType(def().block);const store=new ExtensionCabinetStore(world,def(),d.id,position);pack.setDynamicProperty(store.legacy,'{bad');client.cabinet({type:def().block,dimension:d.id,position});system.advance(15);assert.equal(store.raw(store.key),undefined);assert.equal(pack.getDynamicProperty(store.legacy),'{bad');assert.throws(()=>host.load(b),/STORAGE_MIGRATION_PENDING/);
});
test('legacy effects migrate once into host online duration and reject unknown rows',()=>{
 const p=makePlayer(),id=NS+':double_damage',raw=JSON.stringify({double_damage:{end:system.currentTick+200,amplifier:1}});importExternalEffects(p,NS,raw,bundle.effects);assert.equal(activeStatus(statusNow(p),id).ticks,200);system.advance(10);const before=activeStatus(statusNow(p),id).ticks;importExternalEffects(p,NS,raw,bundle.effects);assert.equal(activeStatus(statusNow(p),id).ticks,before);assert.throws(()=>migrateLegacyEffects('{bad',NS,bundle.effects,0));assert.throws(()=>migrateLegacyEffects(JSON.stringify({alien:{end:200,amplifier:0}}),NS,bundle.effects,0));
});
test('effect write failure never creates a receipt without the effect',()=>{const p=makePlayer(),raw=JSON.stringify({double_damage:{end:system.currentTick+100,amplifier:0}});p.failSet=true;assert.throws(()=>importExternalEffects(p,NS,raw,bundle.effects));assert.equal(p.getDynamicProperty(CUSTOM_STATUS_KEY),undefined);importExternalEffects(p,NS,raw,bundle.effects);assert(activeStatus(statusNow(p),NS+':double_damage'));});
test('same drink base and addon effects both pause during offline world time',()=>{
 const p=makePlayer();applyCustomEffect(p,{effect:KT+':bloody_mary',duration:30,amplifier:0});applyCustomEffect(p,{effect:NS+':double_damage',duration:30,amplifier:0});system.advance(10);world.afterEvents.playerLeave.emit({playerId:p.id});players=players.filter(x=>x!==p);const a=readStatus(p.getDynamicProperty(CUSTOM_STATUS_KEY));system.advance(1000);players.push(p);world.afterEvents.playerSpawn.emit({player:p,initialSpawn:true});assert.deepEqual(statusNow(p).entries,a.entries);
});
test('strong short and weak long effects share base stacking semantics',()=>{
 const id=NS+':double_damage';let state={schema:1,entries:[]};state=addStatus(state,id,200,0);state=addStatus(state,id,20,2);assert.equal(activeStatus(state,id).amplifier,2);assert.equal(activeStatus(advanceStatus(state,21),id).amplifier,0);
});
test('milk clears base and addon effects and prevents delayed legacy resurrection',()=>{
 const p=makePlayer();applyCustomEffect(p,{effect:KT+':bloody_mary',duration:30,amplifier:0});applyCustomEffect(p,{effect:NS+':double_damage',duration:30,amplifier:0});world.afterEvents.itemCompleteUse.emit({source:p,itemStack:{typeId:'minecraft:milk_bucket'}});assert.equal(statusNow(p).entries.length,0);importExternalEffects(p,NS,JSON.stringify({double_damage:{end:system.currentTick+200,amplifier:2}}),bundle.effects);assert.equal(statusNow(p).entries.length,0);
});
test('death clears shared state, not only one addon timer',()=>{const p=makePlayer();applyCustomEffect(p,{effect:NS+':double_damage',duration:30,amplifier:0});world.afterEvents.entityDie.emit({deadEntity:p,damageSource:{}});assert.equal(statusNow(p).entries.length,0);});
test('cross-pack effects use read-only snapshots, never host DP access',()=>{
 players=[];const p=makePlayer(),{pack,wrap}=packWorld(),other=wrap(p),client=createFoundationClient(system,pack,bundle,()=>true),raw=JSON.stringify({double_damage:{end:system.currentTick+200,amplifier:1}});other.setDynamicProperty(NS+':effects',raw);assert.equal(p.getDynamicProperty(NS+':effects'),undefined);client.migrateEffects();system.advance(15);assert.equal(other.getDynamicProperty(NS+':effects'),undefined);assert(activeStatus(statusNow(p),NS+':double_damage'));assert.equal(other.getDynamicProperty(CUSTOM_STATUS_KEY),undefined);assert.equal(client.read(other).double_damage.amplifier,1);
});
test('SDK and adapter contain no cabinet whitelist or shadow persistent effect engine',()=>{
 const furniture=fs.readFileSync(liquor+'runtime/BP/scripts/furniture.js','utf8'),effects=fs.readFileSync(liquor+'runtime/BP/scripts/effects.js','utf8');assert(!furniture.includes('VISUAL_ITEMS'));assert(!furniture.includes('function cabinet('));assert(!effects.includes('setDynamicProperty'));assert(!effects.includes('world.getAbsoluteTime'));
});

test('full current addon payload fits bounded framing and installs through actual host transport',()=>{
 const packets=packetsFor(bundle,'integrationPayload');assert(packets.length>3);assert(packets.length<514);
 const destination=new ExtensionRegistry({recipes:[...BUILTIN_RECIPES,...SHAKER_RECIPES],fluids:FLUIDS,itemExists:()=>true}),transport=new ExtensionTransport(destination);let result;
 for(const p of packets)result=transport.receive(p.id,p.message,system.currentTick);assert(result.ok);assert.equal(destination.allFurniture().length,10);assert.equal(destination.extensions.get(NS).recipes.length,payload.recipes.length);
});

test('pending new placement waits for addon namespace proof, then uses shared transaction',()=>{
 const p=makePlayer(),target={x:++serial*3,y:2,z:0};p.location={...target,z:-1};p.inventory.setItem(0,new ItemStack(def().block,2));host.place({player:p,target,held:handSnapshot(p)});assert(d.getBlock(target).isAir);assert.equal(p.inventory.getItem(0).amount,2);
 host.importSnapshot({source:NS,type:def().block,dimension:d.id,position:target,raw:null});assert.equal(d.getBlock(target).typeId,def().block);assert.equal(p.inventory.getItem(0).amount,1);
});
test('pending placement cannot complete after switching hand',()=>{
 const p=makePlayer(),target={x:++serial*3,y:2,z:0};p.location={...target,z:-1};p.inventory.setItem(0,new ItemStack(def().block,2));host.place({player:p,target,held:handSnapshot(p)});p.selectedSlotIndex=1;host.importSnapshot({source:NS,type:def().block,dimension:d.id,position:target,raw:null});assert(d.getBlock(target).isAir);assert.equal(p.inventory.getItem(0).amount,2);
});
test('missing original cabinet with nonempty legacy is not silently replaced',()=>{const target={x:++serial*3,y:2,z:0};assert.throws(()=>host.importSnapshot({source:NS,type:def().block,dimension:d.id,position:target,raw:legacy(def(),regular.items[5])}),/ORPHAN_LEGACY_STORAGE/);});
test('changed block and dimension/out of reach block transactions',()=>{
 const p=makePlayer(),b=createBlock();p.inventory.setItem(0,new ItemStack(regular.items[0]));p.location={x:0,y:0,z:0};assert.throws(()=>act(p,b),/OUT_OF_REACH/);near(p,b);p.dimension=world.getDimension('nether');assert.throws(()=>act(p,b),/DIMENSION_CHANGED/);p.dimension=d;b.setType('minecraft:stone');assert.throws(()=>act(p,b),/UNKNOWN_FURNITURE/);
});
test('actual addon effect behaviour consumes its vendored SDK snapshots',async()=>{
 players=[];const p=makePlayer();p.health={currentValue:5,effectiveMax:20,setCurrentValue(n){this.currentValue=n;}};
 const {pack}=packWorld(),{createFoundationClient:create}=await import(new URL('runtime/BP/scripts/sdk/tavern-foundation-client.js','file://'+liquor));create(system,pack,bundle,()=>true);
 const {tick}=await import(new URL('runtime/BP/scripts/effects.js','file://'+liquor));applyCustomEffect(p,{effect:NS+':continuous_heal',duration:10,amplifier:1});bus.publish();system.advance(1);tick();assert.equal(p.health.currentValue,7);
});
test('loaded LivingEntity external rows survive player housekeeping and route through the actual addon snapshot',async()=>{
 players=[];const mob=d.spawnEntity('minecraft:zombie',{x:0,y:2,z:0});mob.health={currentValue:5,effectiveMax:20,setCurrentValue(n){this.currentValue=n;}};
 assert.equal(applyCustomEffect(mob,{effect:NS+':continuous_heal',duration:10,amplifier:1}),true);
 tickCustomEffects();assert(CUSTOM_TEST.tracks.has(mob.id));assert(effectSnapshotEntities().includes(mob));bus.publish();system.advance(1);
 const {tick}=await import(new URL('runtime/BP/scripts/effects.js','file://'+liquor));const start=mob.health.currentValue;tick();assert.equal(mob.health.currentValue,start+2);
 tickExternalLivingEffects();assert(activeStatus(statusNow(mob),NS+':continuous_heal'));
 clearCustomEffects(mob);bus.publish();system.advance(1);const before=mob.health.currentValue;tick();assert.equal(mob.health.currentValue,before);mob.remove();
});
test('health-bearing vehicles are not external LivingEntity recipients',()=>{
 const boat=d.spawnEntity('minecraft:boat',{x:0,y:2,z:0});boat.health={currentValue:20,effectiveMax:20};
 assert.equal(applyCustomEffect(boat,{effect:NS+':continuous_heal',duration:10,amplifier:1}),false);boat.remove();
});
test('source heal uses float health and never revives a zero-health recipient',async()=>{
 players=[];const p=makePlayer(),{tick}=await import(new URL('runtime/BP/scripts/effects.js','file://'+liquor));
 p.health={currentValue:Math.fround(5.1),effectiveMax:20,setCurrentValue(n){this.currentValue=n;}};
 applyCustomEffect(p,{effect:NS+':continuous_heal',duration:10,amplifier:0});bus.publish();system.advance(1);tick();
 assert.equal(p.health.currentValue,Math.fround(Math.fround(5.1)+1));
 p.health.currentValue=0;tick();assert.equal(p.health.currentValue,0);clearCustomEffects(p);bus.publish();
});
test('removal/load restores saved external rows without charging unloaded wall time',()=>{
 const mob=d.spawnEntity('minecraft:zombie',{x:0,y:2,z:0});mob.health={currentValue:10,effectiveMax:20};
 applyCustomEffect(mob,{effect:NS+':continuous_heal',duration:10,amplifier:0});tickExternalLivingEffects();const before=readStatus(mob.getDynamicProperty(CUSTOM_STATUS_KEY)).entries[0].ticks;
 world.afterEvents.entityRemove.emit({removedEntityId:mob.id});assert(!CUSTOM_TEST.tracks.has(mob.id));system.currentTick+=1000;
 world.afterEvents.entityLoad.emit({entity:mob});assert.equal(readStatus(mob.getDynamicProperty(CUSTOM_STATUS_KEY)).entries[0].ticks,before);
 system.currentTick++;tickExternalLivingEffects();assert.equal(statusNow(mob).entries[0].ticks,before-1);assert.equal(readStatus(mob.getDynamicProperty(CUSTOM_STATUS_KEY)).entries[0].ticks,before);mob.remove();
});
test('vendored SDK bytes match the host repository source of truth',()=>{
 for(const name of ['protocol.js','tavern-extension-client.js','tavern-foundation-client.js','tavern-effects.js'])assert.equal(fs.readFileSync(liquor+'runtime/BP/scripts/sdk/'+name,'utf8'),fs.readFileSync(new URL('../../sdk/'+name,import.meta.url),'utf8'),name);
});

// Host-native pickup policy applies to every registered cabinet, not a fixed addon ID list.
for(const definition of bundle.furniture.filter(row=>row.kind!=='pendant_lamp'))for(const mode of [GameMode.Survival,GameMode.Creative,GameMode.Adventure])test('external native slot identity '+definition.block+' '+mode,()=>{
 const p=makePlayer(),b=createBlock(definition);near(p,b);p.selectedSlotIndex=7;p.mode=mode;
 const points=definition.kind==='bar_cabinet'?[{x:.8,y:.8,z:0},{x:.2,y:.8,z:0}]:Array.from({length:9},(_,i)=>({x:1-(i%3+.5)/3,y:1-(Math.floor(i/3)+.5)/3,z:0}));
 const originals=points.map((point,i)=>{const item=new ItemStack(compact.items[0]);item.nameTag='slot '+i;item.setLore(['native slot '+i]);p.inventory.setItem(7,item);assert(act(p,b,point));assert.equal(p.inventory.getItem(7),undefined,'Java cabinets split(1), including Creative');return item;});
 const ctx=host.load(b),receipt=JSON.parse(ctx.store.raw(ctx.store.key)).migrationDigest;
 for(let i=points.length-1;i>=0;i--){
  p.inventory.setItem(7,undefined);p.inventory.setItem(1,originals[i]);const soundStart=d.sounds?.length??0;assert(act(p,b,points[i]));
  const received=p.inventory.getItem(7);assert.equal(received.typeId,originals[i].typeId);assert.equal(received.nameTag,originals[i].nameTag);assert.deepEqual(received.meta,originals[i].meta);assert.equal(received.amount,1);assert.equal(p.inventory.getItem(1).amount,1,'do not merge away from main hand');
  const expected=definition.kind==='bar_cabinet'?'kt_pickup.block.glass.place':'kt_pickup.entity.item_frame.remove_item';assert(d.sounds.slice(soundStart).some(x=>x.id===expected));
 }
 assert.equal(JSON.parse(ctx.store.raw(ctx.store.key)).migrationDigest,receipt,'preserve cross-pack migration receipt');assert.equal(d.getEntities({type:KT+':stored_items',location:b.location,maxDistance:2}).length,0);
});
for(const kind of ['bar_cabinet','cellar_cabinet'])test('external '+kind+' preserves native data after failed write and rejects spectator',()=>{
 const p=makePlayer(),b=createBlock(def('oak',kind));near(p,b);const point={x:.8,y:.8,z:0},item=new ItemStack(compact.items[0]);item.nameTag='retry native';p.inventory.setItem(0,item);
 p.mode=GameMode.Spectator;assert.throws(()=>act(p,b,point),/GAME_MODE_LOCKED/);assert.equal(p.inventory.getItem(0).nameTag,item.nameTag);p.mode=GameMode.Survival;
 d.failSpawn=true;try{assert.throws(()=>act(p,b,point));}finally{d.failSpawn=false;}assert.equal(p.inventory.getItem(0).nameTag,item.nameTag);assert(act(p,b,point));
 p.inventory.failAt=p.inventory.writes;assert.throws(()=>act(p,b,point));assert.equal(p.inventory.getItem(0),undefined);assert(act(p,b,point));assert.equal(p.inventory.getItem(0).nameTag,item.nameTag);
});

// Native redstone uses the same host storage transaction and Java launch pose.
for(const wood of ['oak','birch','spruce','dark_oak','cherry'])test('external '+wood+' cellar redstone pops exactly one stored drink',()=>{
 const b=createBlock(def(wood,'cellar_cabinet'),compact.items[0]);let calls=0;
 const result=host.popRedstone(b,{selectionRng:()=>0,motionRng:()=>0,spawn:(dimension,item,position,velocity)=>{calls++;assert.equal(item,compact.items[0]);assert.deepEqual(position,{x:b.location.x+.5,y:b.location.y+.5,z:b.location.z});assert.deepEqual(velocity,{x:0,y:.05,z:-.5});return {remove(){}};}});
 assert.equal(result.status,'LAUNCHED');assert.equal(calls,1);assert.equal(host.load(b).state.slots.filter(Boolean).length,0);
 assert.equal(host.popRedstone(b,{spawn:()=>{throw Error('must not spawn empty');}}).status,'EMPTY');
});
test('external cellar failed projectile creation preserves the exact saved contents',()=>{const b=createBlock(def('oak','cellar_cabinet'),compact.items[0]),before=host.load(b).store.raw(host.load(b).store.key);assert.throws(()=>host.popRedstone(b,{spawn:()=>{throw Error('injected projectile failure');}}),/injected projectile failure/);assert.equal(host.load(b).store.raw(host.load(b).store.key),before);});
test('external bar cabinets cannot use cellar redstone transaction',()=>{const b=createBlock(def(),compact.items[0]);assert.throws(()=>host.popRedstone(b),/NOT_EXTERNAL_CELLAR_CABINET/);assert.equal(host.load(b).state.left,compact.items[0]);});

// These cases drive the actual SDK packets through the current host transport
// and native store. The unavailable actor is retained intact for recovery.
function rejectedCabinetRoute(){
 const {pack}=packWorld(),fixture=isolatedFoundationClient(pack),definition=def(),block=createBlock(definition),player=makePlayer();near(player,block);
 const original=new ItemStack(regular.items[2]);original.nameTag='native inventory stays authoritative';original.setLore(['not a legacy refill']);player.inventory.setItem(0,original);act(player,block);
 const {store}=host.load(block),record=JSON.parse(world.getDynamicProperty('kt:native_items/'+store.key)),carrier=world.getEntity(record.entity);
 const row={type:definition.block,dimension:d.id,position:{...block.location}},raw=legacy(definition);
 pack.setDynamicProperty(store.legacy,raw);
 return {...fixture,pack,definition,block,row,raw,store,carrier,original};
}
function deliverFoundationPackets(fixture,offset){
 let rejected=0,accepted=0;
 for(const packet of fixture.sent.slice(offset)){
  let result;const envelope=JSON.parse(packet.message);
  try{result=bus.transport.receive(packet.id.replace(':foundation_',':extension_'),packet.message,system.currentTick);}
  catch(error){rejected++;fixture.receive({id:KT+':foundation_ack',sourceType:'Server',message:JSON.stringify({source:NS,revision:envelope.revision,ok:false,code:error.code??'INVALID_PACKET'})});}
  if(result){accepted++;fixture.receive({id:KT+':foundation_ack',sourceType:'Server',message:JSON.stringify({...result,source:NS})});}
 }
 return {offset:fixture.sent.length,rejected,accepted};
}
test('foundation unavailable snapshots back off actual native reads and let healthy cabinets progress',t=>{
 const f=rejectedCabinetRoute(),healthy=createBlock(),healthyRow={type:def().block,dimension:d.id,position:{...healthy.location}},healthyStore=host.load(healthy).store;
 f.pack.setDynamicProperty(healthyStore.legacy,legacy(def()));f.carrier.removed=true;
 const raw=world.getDynamicProperty(f.store.key),nativeRaw=world.getDynamicProperty('kt:native_items/'+f.store.key),readEntity=world.getEntity;
 let unavailableReads=0,offset=0,rejected=0,accepted=0;
 world.getEntity=id=>{if(id===f.carrier.id)unavailableReads++;return readEntity(id);};
 try{
  for(let n=0;n<60;n++){
   f.client.cabinet(f.row);f.client.cabinet(healthyRow);f.pump();const result=deliverFoundationPackets(f,offset);offset=result.offset;rejected+=result.rejected;accepted+=result.accepted;system.currentTick++;
  }
  assert(unavailableReads<=3,`identical missing carrier was queried ${unavailableReads} times in 60 ticks`);
  t.diagnostic(JSON.stringify({scope:'actual SDK packets through host transport/native store; 60 ticking-source polls',unavailableNativeLookups:unavailableReads,rejectedTransfers:rejected,acceptedOtherCabinetTransfers:accepted}));
  assert(rejected<=3);assert(accepted>=1,'one broken key must not stop a healthy cabinet');
  assert.equal(f.pack.getDynamicProperty(f.store.legacy),f.raw,'NACK must retain the owner copy');
  assert.equal(f.pack.getDynamicProperty(healthyStore.legacy),undefined);
  assert.equal(world.getDynamicProperty(f.store.key),raw);assert.equal(world.getDynamicProperty('kt:native_items/'+f.store.key),nativeRaw);
  f.carrier.removed=false;
  for(let n=0;n<680&&f.pack.getDynamicProperty(f.store.legacy)!==undefined;n++){
   f.client.cabinet(f.row);f.pump();const result=deliverFoundationPackets(f,offset);offset=result.offset;system.currentTick++;
  }
  assert.equal(f.pack.getDynamicProperty(f.store.legacy),undefined,'a restored original actor must be retried within the finite window');
  const item=f.carrier.getComponent('minecraft:inventory').container.getItem(0);assert.equal(item.nameTag,f.original.nameTag);assert.deepEqual(item.getLore(),f.original.getLore());assert.equal(item.amount,1);
  assert.equal(world.getDynamicProperty(f.store.key),raw,'retry must not replay the empty legacy row over the native contents');
 }finally{f.carrier.removed=false;world.getEntity=readEntity;}
});
test('foundation changed payload bypasses a rejected fingerprint and acknowledged background rows stop transferring',()=>{
 const {pack}=packWorld(),f=isolatedFoundationClient(pack),block=createBlock(),store=host.load(block).store,row={type:def().block,dimension:d.id,position:{...block.location}};
 const ack=(revision,ok)=>f.receive({id:KT+':foundation_ack',sourceType:'Server',message:JSON.stringify({source:NS,revision,ok,code:ok?undefined:'NATIVE_STORAGE_UNAVAILABLE'})});
 pack.setDynamicProperty(store.legacy,'old source');f.client.cabinet(row);f.pump();let begin=f.sent.find(x=>x.id===KT+':foundation_begin');ack(JSON.parse(begin.message).revision,false);
 const before=f.sent.length;f.client.cabinet(row);f.pump();assert.equal(f.sent.length,before,'unchanged failed snapshot must wait');
 pack.setDynamicProperty(store.legacy,'changed source');f.client.cabinet(row);f.pump();begin=f.sent.slice(before).find(x=>x.id===KT+':foundation_begin');assert(begin,'changed raw payload must be eligible immediately');
 ack(JSON.parse(begin.message).revision,true);assert.equal(pack.getDynamicProperty(store.legacy),undefined);
 // The first null-source ACK settles the owner-copy deletion; later unchanged
 // background polls need no repeated host import or native container lookup.
 f.client.cabinet(row);f.pump();const last=f.sent.filter(x=>x.id===KT+':foundation_begin').at(-1);ack(JSON.parse(last.message).revision,true);
 const settled=f.sent.length;for(let i=0;i<100;i++){system.currentTick++;f.client.cabinet(row);f.pump();}assert.equal(f.sent.length,settled);
 f.receive({id:KT+':foundation_request',sourceType:'Server',message:JSON.stringify({source:NS,kind:'cabinet',...row})});f.pump();assert(f.sent.length>settled,'an explicit host request must refresh a cached background ACK');
 const refreshed=JSON.parse(f.sent.filter(x=>x.id===KT+':foundation_begin').at(-1).message).revision;ack(refreshed,false);
 const failed=f.sent.length;for(let i=0;i<21;i++){system.currentTick++;f.client.cabinet(row);f.pump();}assert(f.sent.length>failed,'a later NACK invalidates the old success receipt instead of permanently suppressing recovery');
});
test('foundation unavailable host diagnostic identifies the exact source cabinet without leaking raw contents',()=>{
 const f=rejectedCabinetRoute(),warnings=[],warn=console.warn;f.carrier.removed=true;console.warn=message=>warnings.push(String(message));
 try{
  const row={source:NS,kind:'cabinet',...f.row,raw:f.raw};
  for(const packet of packetsFor(row,'unavailable_context'))system.afterEvents.scriptEventReceive.emit({id:packet.id.replace(':extension_',':foundation_'),message:packet.message,sourceType:'Server'});
  const warning=warnings.find(x=>x.startsWith('[Tavern foundation] '));assert(warning);
  const context=JSON.parse(warning.slice('[Tavern foundation] '.length));
  assert.equal(context.source,NS);assert.equal(context.kind,'cabinet');assert.equal(context.type,f.row.type);assert.equal(context.dimension,d.id);assert.deepEqual(context.position,f.row.position);assert.equal(context.code,'NATIVE_STORAGE_UNAVAILABLE');assert.equal(context.raw,undefined);
  assert.equal(f.pack.getDynamicProperty(f.store.legacy),f.raw);
 }finally{console.warn=warn;f.carrier.removed=false;}
});
test('foundation unavailable retry defers unloaded owners and resumes on the original native actor load',()=>{
 const f=rejectedCabinetRoute(),cell=Object.values(f.row.position).join('_');let offset=0;
 f.carrier.removed=true;
 try{
  f.client.cabinet(f.row);f.pump();offset=deliverFoundationPackets(f,offset).offset;
  f.carrier.removed=false;world.afterEvents.entityLoad.emit({entity:f.carrier});f.flush();
  f.pump();offset=deliverFoundationPackets(f,offset).offset;
  assert.equal(f.pack.getDynamicProperty(f.store.legacy),undefined,'observed native load must bypass a stale unavailable delay');
  // The owner may unload between the block callback and the queue's send tick.
  f.client.cabinet(f.row);d.unloaded.add(cell);const before=f.sent.length;f.pump();assert.equal(f.sent.length,before);
  assert.equal(world.getDynamicProperty(f.store.key)!==undefined,true);
  d.unloaded.delete(cell);f.client.cabinet(f.row);f.pump();assert(f.sent.length>before,'a later loaded-owner callback must remain eligible');
 }finally{f.carrier.removed=false;d.unloaded.delete(cell);}
});
test('foundation unavailable cosmetic maintenance backs off without caching inventory or slowing interactions',t=>{
 const f=rejectedCabinetRoute(),readEntity=world.getEntity,warning=console.warn,warnings=[];let unavailableReads=0;
 f.carrier.removed=true;world.getEntity=id=>{if(id===f.carrier.id)unavailableReads++;return readEntity(id);};console.warn=message=>warnings.push(String(message));
 try{
  for(let n=0;n<60;n++){host.tickBlock(f.block,{background:true});system.currentTick++;}
  assert(unavailableReads<=3);assert(warnings.length<=3);
  t.diagnostic(JSON.stringify({scope:'actual host background cabinet refresh; 60 calls',unavailableNativeLookups:unavailableReads,warnings:warnings.length}));
  const before=unavailableReads;assert.throws(()=>host.load(f.block),/NATIVE_STORAGE_UNAVAILABLE/);assert.equal(unavailableReads,before+1,'player transaction reads remain strict immediately');
  f.carrier.removed=false;world.afterEvents.entityLoad.emit({entity:f.carrier});
  assert.equal(host.tickBlock(f.block,{background:true}),true,'the original entity load clears the cosmetic wait');
  const item=f.carrier.getComponent('minecraft:inventory').container.getItem(0);assert.equal(item.nameTag,f.original.nameTag);assert.deepEqual(item.getLore(),f.original.getLore());assert.equal(item.amount,1);
 }finally{f.carrier.removed=false;world.getEntity=readEntity;console.warn=warning;}
});
test('foundation queued cabinet snapshots coalesce to the latest exact payload and reload has no permanent rejection',()=>{
 const {pack}=packWorld(),f=isolatedFoundationClient(pack),block=createBlock(),store=host.load(block).store,row={type:def().block,dimension:d.id,position:{...block.location}};
 for(let i=0;i<30;i++){pack.setDynamicProperty(store.legacy,'source '+i);f.client.cabinet(row);}
 f.pump();const parts=f.sent.filter(x=>x.id===KT+':foundation_chunk').map(x=>JSON.parse(x.message).data);
 assert.equal(JSON.parse(parts.join('')).raw,'source 29');assert.equal(f.sent.filter(x=>x.id===KT+':foundation_begin').length,1);
 const revision=JSON.parse(f.sent.find(x=>x.id===KT+':foundation_begin').message).revision;
 f.receive({id:KT+':foundation_ack',sourceType:'Server',message:JSON.stringify({source:NS,revision,ok:false,code:'NATIVE_STORAGE_UNAVAILABLE'})});
 const reloaded=isolatedFoundationClient(pack);reloaded.client.cabinet(row);reloaded.pump();assert(reloaded.sent.some(x=>x.id===KT+':foundation_begin'),'only in-memory transport receipt survives, not a permanent refusal');assert.equal(pack.getDynamicProperty(store.legacy),'source 29');
});
