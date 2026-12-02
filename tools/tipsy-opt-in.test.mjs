/** Actual production adapter plus API doubles; no client camera claim. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {Player,world,system,InputPermissionCategory} from '@minecraft/server';
import {TIPSY_ID,TIPSY_OPT_OUT_TAG,TIPSY_YAW_OPT_IN_TAG} from '../runtime/BP/scripts/core/tipsy-visual.js';
import {pulseTipsyVisual,tickTipsyVisuals,tipsyVisualState,forgetTipsyVisual} from '../runtime/BP/scripts/bedrock/tipsy-visual.js';
import {applyCustomEffect,installCustomEffects,statusNow,tickCustomEffects} from '../runtime/BP/scripts/bedrock/custom-effects.js';
test('ordinary tipsy status leaves exact current aim alone; only explicit horizontal-sway opt-in changes it',()=>{
 const p=new Player('tipsy-default-aim',world.getDimension('overworld'));let setters=0;
 p.inputPermissions={isPermissionCategoryEnabled:category=>category===InputPermissionCategory.Camera};
 p.setRotation=value=>{setters++;p.rotation=value;};p.rotation={x:17.4,y:-83.7};
 const initial={...p.rotation};pulseTipsyVisual(p,{ticks:600});system.currentTick+=60;tickTipsyVisuals();
 assert.deepEqual(p.rotation,initial);assert.equal(setters,0);assert.equal(tipsyVisualState(p,{ticks:540}).yawAdapterEnabled,false);
 p.addTag(TIPSY_YAW_OPT_IN_TAG);pulseTipsyVisual(p,{ticks:540});system.currentTick+=20;tickTipsyVisuals();assert.ok(setters>0);
 p.addTag(TIPSY_OPT_OUT_TAG);const after={...p.rotation},count=setters;system.currentTick++;tickTipsyVisuals();assert.equal(setters,count);assert.deepEqual(p.rotation,after);
 forgetTipsyVisual(p.id);
});

test('the status heartbeat restores opted-in sway and milk, leave and respawn clear it',t=>{
 const player=new Player('tipsy-lifecycle',world.getDimension('overworld'));
 player.addTag(TIPSY_YAW_OPT_IN_TAG);
 const getAllPlayers=world.getAllPlayers;
 world.getAllPlayers=()=>[player];
 t.after(()=>{world.getAllPlayers=getAllPlayers;forgetTipsyVisual(player.id);});
 installCustomEffects();
 const status=()=>statusNow(player).entries.find(entry=>entry.id===TIPSY_ID);
 const tracked=()=>tipsyVisualState(player,status()).adapterTracked;
 const apply=()=>{
  assert.equal(applyCustomEffect(player,{effect:TIPSY_ID,duration:30,amplifier:0}),true);
  assert.equal(tracked(),true);
 };
 apply();
 forgetTipsyVisual(player.id);
 system.currentTick+=5;
 tickCustomEffects();
 assert.equal(tracked(),true);

 world.afterEvents.itemCompleteUse.emit({source:player,itemStack:{typeId:'minecraft:milk_bucket'}});
 assert.equal(tracked(),false);
 assert.equal(status(),undefined);

 apply();
 world.afterEvents.playerLeave.emit({playerId:player.id});
 assert.equal(tracked(),false);

 apply();
 world.afterEvents.playerSpawn.emit({player,initialSpawn:false});
 assert.equal(tracked(),false);
 assert.equal(status(),undefined);
});
