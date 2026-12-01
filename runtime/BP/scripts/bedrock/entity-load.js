import {world} from '@minecraft/server';
import {externalVisualRoles} from '../core/extension-content.js';

const dispatchers=new WeakMap();

export function registerEntityLoad(typeIds,handler,{targetWorld=world,externalVisuals=false}={}){
 let dispatcher=dispatchers.get(targetWorld);
 if(!dispatcher){
  const byType=new Map(),byRole=new Map(),untyped=[];
  targetWorld.afterEvents.entityLoad?.subscribe(({entity})=>{
   const type=entity.typeId;
   for(const handle of byType.get(type)??[])run(handle,entity);
   for(const role of externalVisualRoles(type))if(role!==type){
    for(const handle of byRole.get(role)??[])run(handle,entity);
   }
   for(const handle of untyped)run(handle,entity);
  });
  dispatcher={byType,byRole,untyped};
  dispatchers.set(targetWorld,dispatcher);
 }
 if(typeIds===undefined){dispatcher.untyped.push(handler);return;}
 for(const type of typeof typeIds==='string'?[typeIds]:typeIds){
  let handlers=dispatcher.byType.get(type);
  if(!handlers){handlers=[];dispatcher.byType.set(type,handlers);}
  handlers.push(handler);
  if(externalVisuals)dispatcher.byRole.set(type,[...(dispatcher.byRole.get(type)??[]),handler]);
 }
}

function run(handler,entity){
 try{handler(entity);}
 catch(error){console.warn('[Tavern entity load] '+error);}
}
