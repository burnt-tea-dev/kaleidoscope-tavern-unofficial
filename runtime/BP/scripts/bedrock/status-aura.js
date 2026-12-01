import {MolangVariableMap,system} from '@minecraft/server';
import {customAuraRows,sampleStatusAura} from '../core/status-aura.js';

const tracks=new Map(),syntheticInvisibility=new Map();
export const statusAuraDiagnostics={mode:'tavern_custom_only',clientConfirmed:false,emissions:0,errors:[]};

export function indexStatusAura(entity,entries){
 const rows=customAuraRows(entries);
 if(rows.length)tracks.set(entity.id,{entity,rows,at:system.currentTick});
 else tracks.delete(entity.id);
}
export function forgetStatusAura(id){
 tracks.delete(id);
 syntheticInvisibility.delete(id);
}
export function noteSyntheticAuraInvisibility(entity){
 syntheticInvisibility.set(entity.id,system.currentTick+1);
}
export function tickStatusAura(random=Math.random){
 const now=system.currentTick;
 for(const [id,{entity,rows,at}] of tracks)try{
  const active=rows.filter(row=>row.ticks>now-at);
  if(!active.length||entity.isValid===false||entity.getComponent?.('minecraft:health')?.currentValue<=0){
   forgetStatusAura(id);continue;
  }
  const invisibility=entity.getEffect('invisibility');
  const synthetic=(syntheticInvisibility.get(id)??-1)>=now&&invisibility?.duration<=1;
  const emission=sampleStatusAura(entity.getAABB(),active,!!invisibility&&!synthetic,random);
  if(!emission)continue;
  const vars=new MolangVariableMap();
  for(const [i,name] of ['red','green','blue'].entries()){
   const channel=(emission.color>>(16-i*8)&255)/255;
   vars.setFloat('variable.kt_'+name,channel);
   vars.setFloat('variable.kt_v'+['x','y','z'][i],channel*20);
  }
  vars.setFloat('variable.kt_ambient',emission.ambient?1:0);
  entity.dimension.spawnParticle('kaleidoscope_tavern:fx_status_aura',emission.position,vars);
  statusAuraDiagnostics.emissions++;
 }catch(e){
  statusAuraDiagnostics.errors.push(String(e));
  if(statusAuraDiagnostics.errors.length>12)statusAuraDiagnostics.errors.shift();
 }
 for(const [id,until] of syntheticInvisibility)if(until<now)syntheticInvisibility.delete(id);
}
