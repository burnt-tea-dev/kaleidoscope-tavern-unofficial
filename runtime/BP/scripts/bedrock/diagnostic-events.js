import {ScriptEventSource,system,world} from '@minecraft/server';

const key='kaleidoscope_tavern:diagnostic_script_events';

system.afterEvents.scriptEventReceive.subscribe(event=>{
 if(event.id!==key||event.sourceType!==ScriptEventSource.Server)return;
 if(event.message==='on'||event.message==='off')world.setDynamicProperty(key,event.message==='on');
},{namespaces:['kaleidoscope_tavern']});

export function registerDiagnosticScriptEvent(id,handler){
 system.afterEvents.scriptEventReceive.subscribe(event=>{
  if(event.id===id&&world.getDynamicProperty(key)===true)handler(event);
 },{namespaces:['kaleidoscope_tavern']});
}
