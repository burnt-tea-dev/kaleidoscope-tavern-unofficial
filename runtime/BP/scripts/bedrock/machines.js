import {registerEntityLoad} from './entity-load.js';
import {bottlePermutationBlock,bottlePermutationStates} from '../core/bottle-display-schema.js';
import {playWorldSound,spawnWorldParticle} from './feedback-diagnostics.js';
import {emitBurst,tapComplete} from './effect-feedback.js';
import {TAP_EFFECT_TIMING} from '../core/effect-feedback.js';
import {replaceBlockWithoutNaturalDrops} from './scripted-block-change.js';
import {nativeEmptyHandBlockUse} from './java-placement-router.js';
import {registerJavaBlockUseHandler} from './java-placement-router.js';
import {waterSnapshot,setWithWater,restoreWater} from './waterlogging.js';
import {pressingIngredientVisuals,configurePressingIngredients} from './pressing-ingredients.js';
import {feedback} from './immersion.js';
import {pressFeedback,spawnRejectedIngredients,ingredientFeedback} from './pressing-feedback.js';
import {barrelIngredientVisuals,configureBarrelIngredients} from './barrel-ingredients.js';
import {registerProtectedBreakRoute} from './protected-break-router.js';
import {inventory as sharedInventory,canInteract,commitPickupInventory} from './transactions.js';
import {machineIngredientCompatibility,machineIngredientPlan,machineIngredientOutputs,requireUnadoptedMachine} from './machine-item-storage.js';
import {inventoryPickupFeedback} from './pickup-feedback.js';
import {world,system,ItemStack,ItemTypes,BlockPermutation,GameMode} from '@minecraft/server';
import {MachineStore,Locks,machineKey} from '../core/storage.js';
import {newMachine,interact,advanceBarrel,machineEmpty,barrelCells,statusText,filledItem,NS,BARREL_CHECK_INTERVAL} from '../core/machines.js';
import {parseBottle,displayAdd,bottleKey,BottleStore} from '../core/bottles.js';
import {planInventory,commitInventory,isPlainIngredient} from '../core/inventory.js';
import {check} from '../core/util.js';
import {facingForYaw,facingYaw} from '../core/furniture.js';
import {javaSecondaryBypass} from '../core/java-use-order.js';
import {inspectTapSource,finishSourceTap} from './tap-sources.js';
import {FLUIDS} from '../data/fluids.js';
import {MACHINE_VISUAL_MARKER,liquidVisual,isMachineVisual,protectMachineVisual} from '../core/machine-visuals.js';
const CORE=NS+':barrel_core',PART=NS+':barrel_part',TUB=NS+':pressing_tub',TAP=NS+':tap',TAP_OPEN=NS+':open',TUB_FACE='minecraft:block_face',PLACED_EMPTY=NS+':bottle_empty',WATER_BOTTLE=NS+':bottle_water',BOTTLE_FACING=NS+':facing',CARDINAL='minecraft:cardinal_direction',CAULDRON='minecraft:cauldron',CAULDRON_LIQUID='cauldron_liquid',FILL_LEVEL='fill_level';
const OWN_BLOCKS=new Set([CORE,PART,TUB,TAP]);
const TUB_GRAPES=Object.freeze({
 [NS+':grape']:1,[NS+':ice_grape']:2,[NS+':gold_grape']:3,[NS+':green_grape']:4,
 'minecraft:sweet_berries':5,'minecraft:glow_berries':6
});
const CARDINALS=Object.freeze(['north','east','south','west']);
const DIRECTIONS={Up:{x:0,y:1,z:0},Down:{x:0,y:-1,z:0},North:{x:0,y:0,z:-1},South:{x:0,y:0,z:1},East:{x:1,y:0,z:0},West:{x:-1,y:0,z:0}};
const make=(id,count)=>new ItemStack(id,count),store=new MachineStore(world),bottleStore=new BottleStore(world),locks=new Locks(),tapSessions=new Map(),tapGestures=new Map();let serial=0;let registry;
const warningTimes=new Map(),pressedFalls=new Map(),pendingFalls=new Map(),fallDamageFallback=new Set();
const boosterCooldowns=new Map();
export const diagnostics={errors:[],active:true,tap:{opened:0,emptyOpens:0,manualCancels:0,redstoneOpens:0,extracted:0,waterCauldronExtracted:0,carrierRollbacks:0,orphanRepairs:0,scope:'BARREL_CARRIERS_AND_WATER_CAULDRON'}};
function warn(error,key='global'){
 const code=error.code??String(error);diagnostics.errors.push({tick:system.currentTick,key,code});if(diagnostics.errors.length>12)diagnostics.errors.shift();
 if((warningTimes.get(key)??-1000)+100<=system.currentTick){console.warn(`[Tavern] ${key}: ${code}`);warningTimes.set(key,system.currentTick);}
}
const CN={UNEQUAL_INGREDIENT_COUNTS:'各種原料數量必須相同；請空手取回後重新投料。',TAP_NEEDS_CARRIER:'請在酒嘴正下方放置或丟下一個酒館空瓶。',TAP_NO_PRODUCT:'酒桶目前沒有可接出的成品。',INVENTORY_FULL:'背包已滿，交易取消，沒有扣料。',FILL_BARREL_FIRST:'請先装滿4桶相同液體。',FLUID_FULL:'液體已滿。',NO_PRODUCT:'還沒有可接出的成品。',WRONG_CARRIER:'請手持酒館空瓶接酒。',LID_CLOSED:'請先開蓋；發酵時不能再投料。',FERMENTING_LID_LOCKED:'正在發酵，請先取空成品。',MIXED_FLUID:'不能混入不同液體。',NOT_ENOUGH_FLUID:'尚未滿1000 mB，不能裝滿一桶。',BUSY:'機器忙碌，請再試一次。',NO_INGREDIENT:'沒有原料。',UNSUPPORTED_INGREDIENT:'此原料未由可用配方註冊。',REMOVE_INGREDIENTS_FIRST:'請先取出原料。',METADATA_ITEM_REJECTED:'原料有自訂資料，本版拒收，沒有清除資料。',MACHINE_NOT_EMPTY:'只允許拆除空機器；先取回原料、液體和成品。',SPACE_NOT_CLEAR:'酒桶需要完整3×3×3空氣空間，不能跨入未載入區塊。',STRUCTURE_DAMAGED:'酒桶結構不完整，狀態已保留並停止操作。',STATE_CONFLICT:'狀態已變更，沒有重複扣料。',CORE_UNAVAILABLE:'核心未載入，請移近後再試。',STALE_HAND:'手持物已變更，操作取消。',NO_NEARBY_BARREL:'旁邊未找到酒桶。',RECIPE_UNAVAILABLE:'配方來源目前未註冊，原料已保留。',UNKNOWN_ITEM:'附屬產物不存在；原料或成品計數已保留。'};
Object.assign(CN,{BOOSTER_COOLDOWN:'請稍候再使用品質精華。',BOOSTER_EXHAUSTED:'品質精華的耐久已耗盡。',BOOSTER_NOT_DURABLE:'此品質精華缺少耐久資料，操作已取消。',MAXIMUM_QUALITY:'酒桶已達這種品質精華的上限。'});
function tell(player,message){try{player?.onScreenDisplay.setActionBar(message);}catch{}}
function guarded(player,fn){try{return fn();}catch(e){tell(player,'§e'+(CN[e.code]??e.code??'Tavern error'));warn(e,player?.id??'machine');return undefined;}}
function blockAt(dim,p){try{return dim.getBlock(p);}catch{return undefined;}}
function writable(player){check(player&&![GameMode.Adventure,GameMode.Spectator].includes(player.getGameMode()),'GAME_MODE_LOCKED');}
function inv(player){return sharedInventory(player);}
function held(player){return inv(player).getItem(player.selectedSlotIndex);}
function offset(p,d){return {x:p.x+d.x,y:p.y+d.y,z:p.z+d.z};}
export function resolveCore(block){
 if(block?.typeId===CORE||block?.typeId===TUB)return block;
 if(block?.typeId!==PART)return undefined;
 const p=block.location;return blockAt(block.dimension,{x:p.x-block.permutation.getState(NS+':dx'),y:p.y-block.permutation.getState(NS+':dy'),z:p.z-block.permutation.getState(NS+':dz')});
}
/** A read-only HUD view of the barrel the player is looking at. */
export function lookedAtBarrelStatus(player,hit){
 try{
  if(hit?.typeId!==CORE&&hit?.typeId!==PART)return undefined;
  const core=resolveCore(hit);
  if(core?.typeId!==CORE)return undefined;
  const state=store.load(keyFor(core));
  if(!state)return undefined;
  const text=[{translate:'item.kaleidoscope_tavern:barrel.name'},{text:'  丨  '}];
  if(!intact(core))return [...text,{translate:'kt.barrel.damaged'}];
  if(!state.batch)return [...text,{translate:'kt.barrel.not_brewing'}];
  // Same fields as Java BarrelComponentProvider: product/count, quality,
  // and time to the next level (or maximum quality).
  const batch=state.batch,seconds=Math.max(0,Math.floor(batch.ticksRemaining/20));
  text.length=0;
  text.push({translate:`item.${filledItem(state)}.name`},{text:` ×${batch.remaining}  丨  `},
   {translate:`message.kaleidoscope_tavern.barrel.brew_level.${batch.quality}`},{text:'§r  丨  '});
  if(batch.quality===6)text.push({text:'§6'},{translate:'kt.barrel.maximum'});
  else text.push({text:`${String(Math.floor(seconds/60)).padStart(2,'0')}:${String(seconds%60).padStart(2,'0')}`});
  text.push({text:'§r'});
  return text;
 }catch{return undefined;}
}
function requireCore(block){const core=resolveCore(block);check(core&&[CORE,TUB].includes(core.typeId),'CORE_UNAVAILABLE');return core;}
function keyFor(core){return machineKey(core.dimension.id,core.location);}
export function barrelCardinalForYaw(yaw){return CARDINALS[facingForYaw(yaw)];}
function barrelCardinal(block){const cardinal=block?.permutation.getState(CARDINAL);return CARDINALS.includes(cardinal)?cardinal:undefined;}
function intact(core){
 if(core.typeId===TUB)return true;const cardinal=barrelCardinal(core);if(!cardinal)return false;
 return barrelCells(core.location).every(p=>{const b=blockAt(core.dimension,p);if(!b||b.typeId!==(p.core?CORE:PART)||barrelCardinal(b)!==cardinal)return false;return p.core||['x','y','z'].every(k=>b.permutation.getState(NS+':d'+k)===p['d'+k]);});
}
function nearbyVisuals(core){return core.dimension.getEntities({location:{x:core.location.x+.5,y:core.location.y,z:core.location.z+.5},maxDistance:1}).filter(isMachineVisual);}
export function syncVisuals(core,state){
 const key=keyFor(core),wanted=[];
 if(state.kind==='barrel')wanted.push(NS+':barrel_'+(state.open?'open':'closed')+'_visual');
 wanted.push(...barrelIngredientVisuals(state));
 wanted.push(...pressingIngredientVisuals(state));
 const fluid=registry.allFluids().find(f=>f.id===state.fluid);
 const liquid=liquidVisual(fluid,state);if(liquid)wanted.push(liquid);
 const existing=nearbyVisuals(core).filter(e=>e.getDynamicProperty('kt:anchor')===key);
 const chosen=new Map();
 for(const e of existing){if(!wanted.includes(e.typeId)||chosen.has(e.typeId)||e.getDynamicProperty('kt:token')!==state.token)e.remove();else chosen.set(e.typeId,e);}
 for(const type of wanted){let entity=chosen.get(type);
  const shell=type===NS+':barrel_open_visual'||type===NS+':barrel_closed_visual';
  const yaw=shell?facingYaw(bottleFacingFromCardinal(barrelCardinal(core))):0;
  if(!entity){entity=core.dimension.spawnEntity(type,{x:core.location.x+.5,y:core.location.y,z:core.location.z+.5},{initialRotation:yaw});entity.setDynamicProperty('kt:anchor',key);entity.setDynamicProperty(MACHINE_VISUAL_MARKER,true);entity.setDynamicProperty('kt:token',state.token);entity.setDynamicProperty('kt:core',JSON.stringify(core.location));}
  else if(shell)entity.setRotation({x:0,y:yaw});
  if(type===liquid)entity.setProperty('kt_art:amount',state.amount);
  configureBarrelIngredients(entity,core,state);
  configurePressingIngredients(entity,core,state);
 }
}
function safeVisuals(core,state){try{syncVisuals(core,state);}catch(e){warn(e,'visual:'+keyFor(core));}}
function removeVisuals(core){const key=keyFor(core);for(const e of nearbyVisuals(core))if(e.getDynamicProperty('kt:anchor')===key)e.remove();}
export function initializeTub(block){
 check(block.typeId===TUB,'NOT_A_PRESS');const key=keyFor(block);check(store.raw(key)===undefined,'STORAGE_CONFLICT');requireUnadoptedMachine(block);const state=newMachine('pressing_tub',`${system.currentTick}-${++serial}`);store.save(key,state,-1);return state;
}
export function createBarrel(player,target){
 writable(player);check(registry,'STARTING');const dimension=player.dimension;
 const key=machineKey(dimension.id,target);
 return locks.with([key,player.id],()=>{
  const h=held(player);check(h?.typeId===NS+':barrel','STALE_HAND');check(store.raw(key)===undefined,'STORAGE_CONFLICT');requireUnadoptedMachine({dimension,location:target});
  const positions=barrelCells(target),blocks=positions.map(p=>blockAt(dimension,p));check(blocks.every(b=>b?.isAir),'SPACE_NOT_CLEAR');
  const original=blocks.map(b=>b.permutation),cardinal=barrelCardinalForYaw(player.getRotation?.().y??0);const state=newMachine('barrel',`${system.currentTick}-${++serial}`);let touched=0;
  const plan=planInventory(inv(player),player.selectedSlotIndex,player.getGameMode()===GameMode.Creative?0:1,[],make);
  const rollback=()=>{
   let failed=false;
   for(let i=0;i<touched;i++)try{blocks[i].setPermutation(original[i]);}catch{failed=true;}
   try{store.restoreRaw(key,undefined);}catch{failed=true;}
   check(!failed,'ROLLBACK_FAILED');
  };
  commitInventory(plan,inv(player),()=>{
   for(let i=0;i<blocks.length;i++){const p=positions[i],states=p.core?{[CARDINAL]:cardinal}:{[NS+':dx']:p.dx,[NS+':dy']:p.dy,[NS+':dz']:p.dz,[CARDINAL]:cardinal};touched=i+1;blocks[i].setPermutation(BlockPermutation.resolve(p.core?CORE:PART,states));}
   store.save(key,state,-1);
  },rollback);
  const core=blockAt(dimension,target);safeVisuals(core,state);return state;
 });
}
export function operate(player,block,action,expected){
 canInteract(player);check(registry,'STARTING');const core=requireCore(block),key=keyFor(core);
 return locks.with([key,player.id],()=>{
  check(intact(core),'STRUCTURE_DAMAGED');const h=held(player);
  if(expected)check(expected.slot===player.selectedSlotIndex&&expected.id===(h?.typeId??'')&&expected.count===(h?.amount??0),'STALE_HAND');
  const state=store.load(key);check(state,'MISSING_STATE');
  const booster=action==='use'&&state.kind==='barrel'?registry.barrelQualityBooster?.(h?.typeId):undefined;
  const boosterKey=booster?player.id+'|'+booster.item:undefined;
  if(booster)check(system.currentTick>=(boosterCooldowns.get(boosterKey)??0),'BOOSTER_COOLDOWN');
  const command={action,held:h?{id:h.typeId,count:h.amount,maxAmount:h.maxAmount}:undefined,creative:player.getGameMode()===GameMode.Creative};
  if(action==='use'&&!booster)command.compatibleSlots=machineIngredientCompatibility(core,state,h);
  if(action==='remove_ingredient'&&state.kind==='pressing_tub')command.removeCount=player.isSneaking?64:1;
  const tx=interact(state,command,registry,registry.allFluids());
  if(action==='inspect'){tell(player,tx.message);return tx;}
  // Native ingredient storage may accept arbitrary original stacks. Changing a
  // fluid/carrier type still uses a generated output and retains its own guard.
  if((tx.fluidTransfer||action==='extract')&&h)check(isPlainIngredient(h,make),'METADATA_ITEM_REJECTED');
  for(const out of tx.give)check(ItemTypes.get(out.id),'UNKNOWN_ITEM',out.id);
  const native=machineIngredientPlan(core,state,tx.state,h);
  if(action==='remove_ingredient')tx.give=machineIngredientOutputs(native,tx.give,tx.ingredientSlot);
  const c=inv(player),plan=planInventory(c,player.selectedSlotIndex,tx.take,tx.give,make),original=store.raw(key);
  let exhausted=false;
  if(tx.booster?.damage){
   const damaged=h.clone(),durability=damaged.getComponent('minecraft:durability');
   check(durability,'BOOSTER_NOT_DURABLE');check(durability.damage<durability.maxDurability,'BOOSTER_EXHAUSTED');
   if(!command.creative){
    durability.damage=Math.min(durability.maxDurability,durability.damage+tx.booster.damage);exhausted=durability.damage===durability.maxDurability;
    plan.after[player.selectedSlotIndex]=damaged;if(!plan.changes.includes(player.selectedSlotIndex))plan.changes.push(player.selectedSlotIndex);
   }
  }
  commitPickupInventory(plan,c,player,()=>{native.apply();store.save(key,tx.state,state.revision);},()=>{try{native.rollback();}finally{store.restoreRaw(key,original);}});
  native.finish();
  if(tx.booster){
   boosterCooldowns.set(boosterKey,system.currentTick+tx.booster.cooldownTicks);safeVisuals(core,tx.state);
   // Java Mead essence announces a successful boost; other extensions stay quiet.
   if(tx.booster.item==='kaleidoscope_dim_wine:mead_essence')tell(player,{rawtext:[{text:'§a'},{translate:'kaleidoscope_tavern.message.barrel_quality_up'},{text:'§r'}]});
   if(exhausted)playWorldSound(core.dimension,'random.break',core.location,{volume:.8,pitch:.8+Math.random()*.4});
   return tx;
  }
  if(plan.received>0&&(action==='remove_ingredient'||tx.fluidTransfer))inventoryPickupFeedback(player);
  safeVisuals(core,tx.state);if(action==='remove_ingredient'||action==='use'&&tx.state.slots.some((v,i)=>v?.count!==(state.slots[i]?.count)))ingredientFeedback(core,action==='remove_ingredient');else feedback(core,action==='lid'?(tx.state.open?'open':'close'):action==='remove_ingredient'?'take':action==='extract'?'fill':tx.state.amount>state.amount?'empty':'fill',tx.state.revision);return tx;
 });
}
export function tubTilted(block){return ['north','east','south','west'].includes(block?.permutation.getState(TUB_FACE));}
export function press(block,entity,fallDistance){
 const player=entity?.typeId==='minecraft:player';
 if(!entity||!player&&!entity.getComponent?.('minecraft:health')||fallDistance<.5||tubTilted(block)||pendingFalls.has(entity.id))return;
 return guarded(player?entity:undefined,()=>{if(player)canInteract(entity);const key=keyFor(block);return locks.with([key],()=>{
  const state=store.load(key);check(state,'MISSING_STATE');const tx=interact(state,{action:'press'},registry,registry.allFluids());
  const native=machineIngredientPlan(block,state,tx.state),original=store.raw(key);let drops=[];
  if(tx.eject)tx.eject=machineIngredientOutputs(native,tx.eject,0);
  try{native.apply();store.save(key,tx.state,state.revision);drops=spawnRejectedIngredients(block,tx.eject);}
  catch(error){let failed=false;for(const e of drops)try{e.remove();}catch{failed=true;}try{native.rollback();}catch{failed=true;}try{store.restoreRaw(key,original);}catch{failed=true;}check(!failed,'ROLLBACK_FAILED');throw error;}
  native.finish();
  pressedFalls.set(entity.id,{tick:system.currentTick,pressed:tx.pressed});if(pressedFalls.size>256)for(const[id,v]of pressedFalls)if(system.currentTick-v.tick>2)pressedFalls.delete(id);safeVisuals(block,tx.state);pressFeedback(block,tx);return tx;
 });});
}
export function tickBarrel(block,elapsed=97){
 return guarded(undefined,()=>{if(!registry)return;const key=keyFor(block);return locks.with([key],()=>{
  const s=store.load(key);check(s,'MISSING_STATE');check(intact(block),'STRUCTURE_DAMAGED');const next=advanceBarrel(s,registry,elapsed);
  if(next!==s){const native=machineIngredientPlan(block,s,next),original=store.raw(key);
   try{native.apply();store.save(key,next,s.revision);}catch(error){try{native.rollback();}finally{store.restoreRaw(key,original);}throw error;}native.finish();
  }safeVisuals(block,next);return next;
 });});
}
export function tapCardinal(tap){
 const face=tap?.permutation.getState('minecraft:block_face');
 if(['north','east','south','west'].includes(face))return face;
 return tap?.permutation.getState('minecraft:cardinal_direction');
}
const TAP_BACK=Object.freeze({north:{x:0,y:0,z:1},south:{x:0,y:0,z:-1},east:{x:-1,y:0,z:0},west:{x:1,y:0,z:0}});
function tapSourceBlock(tap){const facing=tapCardinal(tap),d=TAP_BACK[facing];return d?blockAt(tap.dimension,offset(tap.location,d)):undefined;}
export function findTapCore(tap){
 const facing=tapCardinal(tap),source=tapSourceBlock(tap);if(source?.typeId!==PART)return undefined;
 const dy=source.permutation.getState(NS+':dy'),dx=source.permutation.getState(NS+':dx'),dz=source.permutation.getState(NS+':dz');
 if(dy!==1||barrelCardinal(source)!==facing)return undefined;
 const valid=(facing==='north'&&dx===0&&dz===-1)||(facing==='south'&&dx===0&&dz===1)||(facing==='west'&&dx===-1&&dz===0)||(facing==='east'&&dx===1&&dz===0);
 if(!valid)return undefined;const core=resolveCore(source);return core?.typeId===CORE&&barrelCardinal(core)===facing?core:undefined;
}
function cauldronState(block){
 if(block?.typeId!==CAULDRON)return undefined;const liquid=block.permutation.getState(CAULDRON_LIQUID),level=block.permutation.getState(FILL_LEVEL);
 return typeof liquid==='string'&&Number.isInteger(level)?{block,liquid,level}:undefined;
}
function waterCauldronSource(tap){const state=cauldronState(tapSourceBlock(tap));return state?.liquid==='water'&&state.level>0?state:undefined;}
function waterCauldronDestination(tap){
 const block=blockAt(tap.dimension,tapBelow(tap));if(block?.typeId===PLACED_EMPTY)return {kind:'bottle',block};
 const state=cauldronState(block);if(block?.typeId===CAULDRON&&!state)return {kind:'cauldron',block};
 return state?.liquid==='water'&&state.level<6?{kind:'cauldron',...state}:undefined;
}

function tapKey(block){const p=block.location;return `${block.dimension.id}/${p.x}_${p.y}_${p.z}`;}
function tapGesture(player,tap,first){
 const key=`${player.id}/${tapKey(tap)}`,now=system.currentTick,old=tapGestures.get(key);
 const edge=first===true||!old||now-old.lastEvent>2;
 tapGestures.set(key,{lastEvent:now,lastAction:edge?now:old.lastAction});
 if(tapGestures.size>256)for(const[k,v]of tapGestures)if(now-v.lastEvent>100)tapGestures.delete(k);
 return edge&&old?.lastAction!==now;
}
function tapOpen(block){return (block?.permutation.getState(TAP_OPEN)??0)===1;}
function setTapOpen(block,value){block.setPermutation(block.permutation.withState(TAP_OPEN,value?1:0));}
function tapBelow(block){return {x:block.location.x,y:block.location.y-1,z:block.location.z};}
function tapCarrierEntity(tap,carrierId){
 const below=tapBelow(tap);
 for(const e of tap.dimension.getEntities({type:'minecraft:item',location:below,volume:{x:1,y:1,z:1}})){
  try{const stack=e.getComponent('minecraft:item')?.itemStack;if(stack?.typeId===carrierId&&stack.amount>0)return e;}catch{}
 }
 return undefined;
}
export function bottleFacingFromCardinal(direction){const facing={north:0,east:1,south:2,west:3}[direction];check(facing!==undefined,'BAD_FACING');return facing;}
function tapCarrier(tap,carrierId){
 const below=blockAt(tap.dimension,tapBelow(tap));
 if(carrierId===NS+':empty_bottle'&&below?.typeId===PLACED_EMPTY)return {kind:'block',block:below,facing:bottleFacingFromCardinal(below.permutation.getState(CARDINAL))};
 const entity=tapCarrierEntity(tap,carrierId);return entity?{kind:'entity',entity,facing:0}:undefined;
}
function tapSound(block,open){playWorldSound(block.dimension,open?'open.iron_trapdoor':'close.iron_trapdoor',block.location,{volume:1,pitch:.8});}
function tapParticle(block,empty=false,fluid='water'){
 if(empty)return emitBurst(block.dimension,block.location,'tap_empty');
 spawnWorldParticle(block.dimension,fluid==='lava'?'kt_assets_a17:lava_tap_drip':'kt_assets_a17:water_tap_drip',{x:block.location.x+.5,y:block.location.y+.25,z:block.location.z+.5});
}
function cancelTapSession(block,manual=false){
 const key=tapKey(block),s=tapSessions.get(key);if(s?.timer)system.clearRun(s.timer);tapSessions.delete(key);
 if(tapOpen(block)){setTapOpen(block,false);tapSound(block,false);}if(manual)diagnostics.tap.manualCancels++;return !!s;
}
function scheduleTapParticles(block,key,session,empty,fluid='water'){
 for(const i of (empty?TAP_EFFECT_TIMING.emptyTicks:TAP_EFFECT_TIMING.dripTicks))system.runTimeout(()=>{const b=blockAt(block.dimension,block.location);if(tapSessions.get(key)!==session||!b||b.typeId!==TAP||!tapOpen(b))return;tapParticle(b,empty,fluid);},i);
}
function tapCanExtract(core,tap,player){
 try{
  const state=store.load(keyFor(core));if(!state?.batch){if(player)tell(player,'§e'+CN.TAP_NO_PRODUCT);return false;}
  const carrier=state.batch.carrier;if(!tapCarrier(tap,carrier)){if(player)tell(player,'§e'+CN.TAP_NEEDS_CARRIER);return false;}
  return true;
 }catch(e){if(player)warn(e,player.id);return false;}
}
function createTapOutput(tap,itemId,facing=0,replacePlacedCarrier=false){
 check(ItemTypes.get(itemId),'UNKNOWN_ITEM');const belowPos=tapBelow(tap),below=blockAt(tap.dimension,belowPos);check(below,'CORE_UNAVAILABLE');
 const parsed=parseBottle(itemId);
 if(replacePlacedCarrier)check(parsed&&below.typeId===PLACED_EMPTY,'TAP_CARRIER_CHANGED');
 if(parsed&&(below.isAir||replacePlacedCarrier)){
  const key=bottleKey(tap.dimension.id,belowPos);check(bottleStore.raw(key)===undefined,'STORAGE_CONFLICT');
  const old=below.permutation,raw=bottleStore.raw(key),state=displayAdd(undefined,itemId,facing);
  // Java replaces the placed carrier in situ; script replacement is not a break.
  // Guard BOTH conversion and rollback against queued native onBreak callbacks.
  try{replaceBlockWithoutNaturalDrops(below,BlockPermutation.resolve(bottlePermutationBlock(state),bottlePermutationStates(state)));bottleStore.save(key,state,-1);}
  catch(e){try{replaceBlockWithoutNaturalDrops(below,old);}catch{}try{bottleStore.restore(key,raw);}catch{}throw e;}
  return ()=>{try{replaceBlockWithoutNaturalDrops(below,old);}catch{}try{bottleStore.restore(key,raw);}catch{}};
 }
 const drop=tap.dimension.spawnItem(make(itemId,1),{x:belowPos.x+.5,y:belowPos.y+.5,z:belowPos.z+.5});
 return ()=>{try{drop.remove();}catch{}};
}
function consumeTapCarrier(tap,carrier,carrierId){
 if(carrier?.kind==='block'){
  const block=carrier.block;check(carrierId===NS+':empty_bottle'&&block?.typeId===PLACED_EMPTY,'TAP_CARRIER_CHANGED');const old=block.permutation;
  replaceBlockWithoutNaturalDrops(block,BlockPermutation.resolve('minecraft:air'));
  return ()=>{diagnostics.tap.carrierRollbacks++;try{replaceBlockWithoutNaturalDrops(block,old);}catch(err){warn(err,'tap-carrier-rollback');}};
 }
 const entity=carrier?.entity,comp=entity?.getComponent?.('minecraft:item'),stack=comp?.itemStack;check(stack?.typeId===carrierId&&stack.amount>0,'TAP_CARRIER_CHANGED');
 const original=stack.clone(),at={...entity.location};let remainder;
 try{
  if(original.amount>1){const rest=original.clone();rest.amount--;remainder=tap.dimension.spawnItem(rest,at);}
  entity.remove();
 }catch(e){try{remainder?.remove();}catch{}throw e;}
 return ()=>{diagnostics.tap.carrierRollbacks++;try{remainder?.remove();}catch{}try{tap.dimension.spawnItem(original,at);}catch(err){warn(err,'tap-carrier-rollback');}};
}
export function finishTapExtraction(tap,expectedCoreLocation){
 check(tap?.typeId===TAP,'NOT_TAP');const core=findTapCore(tap);if(!core||core.typeId!==CORE)return false;
 if(expectedCoreLocation&&['x','y','z'].some(k=>core.location[k]!==expectedCoreLocation[k]))return false;
 const key=keyFor(core);
 return locks.with([key,tapKey(tap)],()=>{
  check(intact(core),'STRUCTURE_DAMAGED');const state=store.load(key);check(state?.batch,'NO_PRODUCT');
  const carrierId=state.batch.carrier,carrier=tapCarrier(tap,carrierId);check(carrier,'TAP_CARRIER_CHANGED');
  const tx=interact(state,{action:'extract',held:{id:carrierId,count:1}},registry,registry.allFluids());check(tx.take===1&&tx.give.length===1,'TAP_EXTRACT_SHAPE');
  const outputId=tx.give[0].id;check(ItemTypes.get(outputId),'UNKNOWN_ITEM');
  const replacePlacedCarrier=carrier.kind==='block'&&!!parseBottle(outputId);
  const raw=store.raw(key);let undoCarrier,undoOutput;
  try{
   // A placed drink bottle transforms directly, without an intermediate air block.
   // Item-entity carriers and non-bottle outputs still consume exactly one carrier.
   if(!replacePlacedCarrier)undoCarrier=consumeTapCarrier(tap,carrier,carrierId);
   undoOutput=createTapOutput(tap,outputId,carrier.facing??0,replacePlacedCarrier);
   store.save(key,tx.state,state.revision);
  }catch(e){
   try{undoOutput?.();}catch{}try{undoCarrier?.();}catch{}try{store.restoreRaw(key,raw);}catch{}throw e;
  }
  safeVisuals(core,tx.state);tapComplete(tap);diagnostics.tap.extracted++;return tx;
 });
}
function sameLocation(a,b){return !!a&&!!b&&a.x===b.x&&a.y===b.y&&a.z===b.z;}
export function finishWaterCauldronTap(tap,expectedSourceLocation){
 check(tap?.typeId===TAP,'NOT_TAP');const source=waterCauldronSource(tap);if(!source||expectedSourceLocation&&!sameLocation(source.block.location,expectedSourceLocation))return false;
 const destination=waterCauldronDestination(tap);if(!destination)return false;const old=destination.block.permutation;
 try{
  if(destination.kind==='bottle')replaceBlockWithoutNaturalDrops(destination.block,BlockPermutation.resolve(WATER_BOTTLE,{[CARDINAL]:'north'}));
  else replaceBlockWithoutNaturalDrops(destination.block,destination.block.permutation.withState(CAULDRON_LIQUID,'water').withState(FILL_LEVEL,6));
 }catch(e){try{replaceBlockWithoutNaturalDrops(destination.block,old);}catch{}throw e;}
 tapComplete(tap,'water_cauldron',destination.kind==='bottle');
 diagnostics.tap.waterCauldronExtracted++;return true;
}
function currentTapExtraction(tap,player){
 const core=findTapCore(tap);
 if(core&&tapCanExtract(core,tap,player)){
  const batch=store.load(keyFor(core))?.batch,out=batch?.output?.item??batch?.output?.byQuality?.[batch.quality-1];
  return {kind:'barrel',core,fluid:out===NS+':molotov'?'lava':'water'};
 }
 const source=waterCauldronSource(tap),destination=waterCauldronDestination(tap);
 if(source&&destination)return {kind:'water_cauldron',source:source.block,destination:destination.block,fluid:'water'};
 const match=inspectTapSource(tap);
 return match?{kind:match.kind,source:match.source,destination:match.destination,fluid:match.particle}:{kind:'empty',fluid:'water'};
}
function finishTapSession(key){
 const s=tapSessions.get(key);if(!s)return;tapSessions.delete(key);
 const tap=blockAt(s.dimension,s.location);if(!tap||tap.typeId!==TAP)return;
 if(tapOpen(tap)){setTapOpen(tap,false);tapSound(tap,false);}
 if(!s.extracting)return;
 guarded(undefined,()=>{
  // Java's scheduled tick reselects the behavior from the current blocks.
  // The opening owns its timer/cancellation, not a stale source kind.
  const current=currentTapExtraction(tap);
  if(current.kind==='barrel')return finishTapExtraction(tap,current.core.location);
  if(current.kind==='water_cauldron')return finishWaterCauldronTap(tap,current.source.location);
  if(current.kind!=='empty')return finishSourceTap(tap,{kind:current.kind,sourceLocation:current.source.location,destinationLocation:current.destination.location});
 });
}
export function tryOpenTap(tap,player,{redstone=false}={}){
 check(tap?.typeId===TAP,'NOT_TAP');if(tapOpen(tap))return false;
 const key=tapKey(tap),current=currentTapExtraction(tap,player),extract=current.kind!=='empty',ticks=extract?TAP_EFFECT_TIMING.extract:TAP_EFFECT_TIMING.empty;
 setTapOpen(tap,true);tapSound(tap,true);diagnostics.tap.opened++;if(redstone)diagnostics.tap.redstoneOpens++;if(!extract)diagnostics.tap.emptyOpens++;
 const session={extracting:extract,dimension:tap.dimension,location:{...tap.location}};
 tapSessions.set(key,session);scheduleTapParticles(tap,key,session,!extract,current.fluid);
 // Register closing after tick6's particle: Java emits before shutting off.
 session.timer=system.runTimeout(()=>{if(tapSessions.get(key)===session)finishTapSession(key);},ticks);return true;
}
export function toggleTap(tap,player){
 if(tapOpen(tap)){cancelTapSession(tap,true);return false;}return tryOpenTap(tap,player);
}
export function repairTap(tap){
 if(tap?.typeId!==TAP)return false;const key=tapKey(tap),s=tapSessions.get(key);
 if(tapOpen(tap)&&!s){setTapOpen(tap,false);diagnostics.tap.orphanRepairs++;return true;}
 if(!tapOpen(tap)&&s){if(s.timer)system.clearRun(s.timer);tapSessions.delete(key);diagnostics.tap.orphanRepairs++;return true;}return false;
}
export function tapRedstoneUpdate(ev){
 if(ev?.firstUpdate===true||!Number.isFinite(ev?.powerLevel)||!Number.isFinite(ev?.previousPowerLevel)||ev.powerLevel<=0||ev.previousPowerLevel>0)return false;
 const d=ev.block.dimension,at={...ev.block.location},type=ev.block.typeId;system.run(()=>guarded(undefined,()=>{const tap=blockAt(d,at);check(tap?.typeId===type,'BLOCK_CHANGED');tryOpenTap(tap,undefined,{redstone:true});}));return true;
}
export function dismantle(player,block){
 writable(player);
 if(block?.typeId===TAP){const c=inv(player),plan=planInventory(c,player.selectedSlotIndex,0,player.getGameMode()===GameMode.Creative?[]:[{id:TAP,count:1}],make),old=block.permutation;
  cancelTapSession(block,false);commitInventory(plan,c,()=>replaceBlockWithoutNaturalDrops(block,BlockPermutation.resolve('minecraft:air')),()=>block.setPermutation(old));return;
 }
 const core=requireCore(block),key=keyFor(core);
 return locks.with([key,player.id],()=>{
  check(intact(core),'STRUCTURE_DAMAGED');const state=store.load(key);check(state,'MISSING_STATE');
  const positions=state.kind==='barrel'?barrelCells(core.location):[core.location];const blocks=positions.map(p=>blockAt(core.dimension,p));check(blocks.every(Boolean),'CORE_UNAVAILABLE');
  // Java drops the barrel itself; pressing tubs additionally drop their item
  // slot. Uncontained liquid is lost on destruction, as in the Java blocks.
  const native=machineIngredientPlan(core,state,undefined);
  const give=player.getGameMode()===GameMode.Creative?[]:[{id:state.kind==='barrel'?NS+':barrel':TUB,count:1},...(state.kind==='pressing_tub'?native.before.filter(Boolean).map(stack=>({stack,count:stack.amount,exact:true})):[])];
  const old=blocks.map(waterSnapshot),raw=store.raw(key);const plan=planInventory(inv(player),player.selectedSlotIndex,0,give,make);
  let touched=0;
  commitInventory(plan,inv(player),()=>{native.apply();for(let i=0;i<blocks.length;i++){touched=i+1;setWithWater(blocks[i],BlockPermutation.resolve('minecraft:air'));}store.remove(key,state.revision);},()=>{
   let failed=false;
   try{native.rollback();}catch{failed=true;}
   for(let i=0;i<touched;i++)try{restoreWater(blocks[i],old[i]);}catch{failed=true;}
   // A blocked cell must not suppress recovery of the other cells or the
   // saved source record. Report incomplete recovery after every attempt.
   try{store.restoreRaw(key,raw);}catch{failed=true;}
   check(!failed,'ROLLBACK_FAILED');
  });native.finish();
  try{removeVisuals(core);}catch(e){warn(e,key);}
 });
}
export function setRegistry(value){registry=value;}
export function registerMachineComponents({blockComponentRegistry:b,itemComponentRegistry:i}){
 b.registerCustomComponent(NS+':pressing_tub',{onPlayerInteract:nativeEmptyHandBlockUse,
  beforeOnPlayerPlace:ev=>{try{check(store.raw(machineKey(ev.block.dimension.id,ev.block.location))===undefined,'STORAGE_CONFLICT');requireUnadoptedMachine(ev.block);}catch(e){ev.cancel=true;system.run(()=>tell(ev.player,'§e'+(CN[e.code]??e.code)));}},
  onPlace:ev=>guarded(undefined,()=>initializeTub(ev.block)),onEntityFallOn:ev=>press(ev.block,ev.entity,ev.fallDistance),onTick:ev=>guarded(undefined,()=>{const s=store.load(keyFor(ev.block));if(s)safeVisuals(ev.block,s);})});
 b.registerCustomComponent(NS+':barrel_core',{onPlayerInteract:nativeEmptyHandBlockUse,onTick:ev=>tickBarrel(ev.block,BARREL_CHECK_INTERVAL)});b.registerCustomComponent(NS+':barrel_part',{onPlayerInteract:nativeEmptyHandBlockUse,});b.registerCustomComponent(NS+':tap',{
  onTick:ev=>guarded(undefined,()=>repairTap(ev.block)),onRedstoneUpdate:tapRedstoneUpdate,
  onPlayerInteract:ev=>{
   const player=ev.player,block=ev.block;if(!player||javaSecondaryBypass(player,held(player)?.typeId)||!tapGesture(player,block,true))return;
   const d=block.dimension,p={...block.location};system.run(()=>guarded(player,()=>{const tap=blockAt(d,p);check(tap?.typeId===TAP,'BLOCK_CHANGED');toggleTap(tap,player);}));
  }
 });
 i.registerCustomComponent(NS+':place_barrel',{onUseOn:ev=>guarded(ev.source,()=>{const d=DIRECTIONS[ev.blockFace];check(d,'UNKNOWN_FACE');return createBarrel(ev.source,offset(ev.block.location,d));})});
}
function machineUsePlan(block,item){
 const type=block.typeId,heldItem=item?{id:item.typeId,count:item.amount,maxAmount:item.maxAmount}:undefined;
 if(type===TAP)return {kind:'tap'};
 if(type===TUB){
  const state=store.load(keyFor(block));if(!state)return undefined;
  const action=!heldItem?(state.slots.some(Boolean)?'remove_ingredient':undefined):'use';if(!action)return undefined;
  try{interact(state,{action,held:heldItem,...(action==='use'?{compatibleSlots:machineIngredientCompatibility(block,state,item)}:{})},registry,registry.allFluids());return {kind:'machine',action};}catch{return undefined;}
 }
 if(type!==PART&&type!==CORE)return undefined;
 const core=resolveCore(block);if(!core)return undefined;
 const state=store.load(keyFor(core));if(!state)return undefined;
 if(heldItem&&registry.barrelQualityBooster?.(heldItem.id)&&state.batch){
  try{interact(state,{action:'use',held:heldItem},registry,registry.allFluids());return {kind:'machine',action:'use'};}catch{return undefined;}
 }
 if(type!==PART)return undefined;
 const dy=block.permutation.getState(NS+':dy'),dx=block.permutation.getState(NS+':dx'),dz=block.permutation.getState(NS+':dz');
 if(dy!==2)return undefined;
 let action;
 if(!state.open)action='lid';
 else if(dx===0&&dz===0)action=heldItem?'use':state.slots.some(Boolean)?'remove_ingredient':undefined;
 else if(!heldItem)action='lid';
 if(!action)return undefined;
 try{interact(state,{action,held:heldItem,...(action==='use'?{compatibleSlots:machineIngredientCompatibility(core,state,item)}:{})},registry,registry.allFluids());return {kind:'machine',action};}catch{return undefined;}
}
/** Native hurt cancellation is scoped to a successful Java-style press only. */
function protectPressFall(event){
 const entity=event.hurtEntity;if(event.cancel||event.damageSource?.cause!=='fall'||!entity||fallDamageFallback.has(entity.id))return;
 const last=pressedFalls.get(entity.id);if(last&&system.currentTick-last.tick<=1){if(last.pressed)event.cancel=true;return;}
 const p=entity.location,block=blockAt(entity.dimension,{x:Math.floor(p.x),y:Math.floor(p.y-.01),z:Math.floor(p.z)});
 if(block?.typeId!==TUB||tubTilted(block)||!registry)return;
 if(entity.typeId==='minecraft:player'&&entity.getGameMode()===GameMode.Spectator)return;
 let s;try{s=store.load(keyFor(block));}catch{return;}
 const r=s?.slots[0]?registry.findPress(s.slots[0].id):undefined;
 if(!r||s.amount>=1000||s.fluid&&s.fluid!==r.fluid)return;
 // Some engines deliver hurt before onEntityFallOn; defer the world mutation
 // and suppress that callback until this same press has committed.
 event.cancel=true;const damage=event.damage,id=entity.id,at={...block.location},dimension=block.dimension;
 pendingFalls.set(id,system.currentTick);
 system.run(()=>{
  pendingFalls.delete(id);const current=blockAt(dimension,at);
  const result=current?.typeId===TUB?press(current,entity,1):undefined;
  if(!result?.pressed){fallDamageFallback.add(id);try{entity.applyDamage(damage,{cause:'fall'});}catch{}finally{fallDamageFallback.delete(id);}}
 });
}
export function installMachineEvents(){
 world.beforeEvents.entityHurt?.subscribe(protectMachineVisual);
 world.beforeEvents.effectAdd?.subscribe(protectMachineVisual);
 diagnostics.fallDamageCancellation=!!world.beforeEvents.entityHurt;
 world.beforeEvents.entityHurt?.subscribe(protectPressFall);

 registerJavaBlockUseHandler(ev=>{
  if(ev.cancel||!OWN_BLOCKS.has(ev.block.typeId))return;
  const player=ev.player,item=held(player),expected={id:item?.typeId??'',count:item?.amount??0,slot:player.selectedSlotIndex};
  if(javaSecondaryBypass(player,expected.id))return;
  const plan=machineUsePlan(ev.block,item);if(!plan)return;
  ev.cancel=true;
  // Touch clients can deliver only an isFirstEvent=false callback for a new
  // press. Use the same per-block gesture edge as the tap, so the first such
  // callback works while duplicate callbacks from one press are ignored.
  if(!tapGesture(player,ev.block,ev.isFirstEvent))return;
  const dimension=ev.block.dimension,location={...ev.block.location},type=ev.block.typeId;
  system.run(()=>guarded(player,()=>{
   check(player.dimension.id===dimension.id,'DIMENSION_CHANGED');const b=blockAt(dimension,location);check(b?.typeId===type,'BLOCK_CHANGED');
   if(plan.kind==='tap'){toggleTap(b,player);return;}
   return operate(player,b,plan.action,expected);
  }));
 });
 registerProtectedBreakRoute({id:'machines',isBlock:block=>OWN_BLOCKS.has(block?.typeId),guard:guarded,recover:({player,block})=>dismantle(player,block)});
 registerEntityLoad(undefined,entity=>{
  if(!isMachineVisual(entity))return;
  system.run(()=>{try{const raw=entity.getDynamicProperty('kt:core'),key=entity.getDynamicProperty('kt:anchor');if(!raw||!key)return;const p=JSON.parse(raw),block=blockAt(entity.dimension,p);if(!block)return;
   const s=store.load(key);if(!s||![TUB,CORE].includes(block.typeId)||s.token!==entity.getDynamicProperty('kt:token')){entity.remove();if(s&&[TUB,CORE].includes(block.typeId))safeVisuals(block,s);}
  }catch(e){warn(e,'entityLoad');}});
 });
}
export const TEST_ACCESS={store,bottleStore,locks,tapSessions,CORE,PART,TUB,TAP,TAP_OPEN};
