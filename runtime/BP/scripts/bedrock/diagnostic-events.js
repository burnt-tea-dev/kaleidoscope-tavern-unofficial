import {system,world} from '@minecraft/server';

const key='kaleidoscope_tavern:diagnostic_script_events';

export function registerDiagnosticScriptEvent(id,handler){
 system.afterEvents.scriptEventReceive.subscribe(event=>{
  if(event.id===id&&world.getDynamicProperty(key)===true)handler(event);
 },{namespaces:['kaleidoscope_tavern']});
}
