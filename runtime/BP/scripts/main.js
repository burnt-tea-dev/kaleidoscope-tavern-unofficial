import {showStandaloneGuide,clearStandaloneGuideSession,hasStandaloneGuideSession,standaloneGuideDiagnostics} from './bedrock/standalone-guide.js';
import {installCookeryGuideEntry} from './core/cookery-guide-entry.js';
import {installEffectIcons,showEffectDetails,effectIconDiagnostics} from './bedrock/effect-icons.js';
import {BUILD_VERSION} from './data/build-version.js';
import {installPickupOverflowEvents} from './bedrock/pickup-overflow.js';
import {feedbackDiagnostics} from './bedrock/feedback-diagnostics.js';
import {storageHitDiagnostics} from './bedrock/stateful-storage-router.js';
import {installNativeStoragePinning,nativeStoragePinningDiagnostics} from './bedrock/native-storage-pinning.js';
import {registerNaturalBreak} from './bedrock/natural-break.js';
import {installMolotovEvents,molotovDiagnostics} from './bedrock/molotov.js';
import {installCreativePickEvents,creativePickDiagnostics} from './bedrock/creative-pick.js';
import {installEffectBar,effectBarDiagnostics} from './bedrock/effect-bar.js';
import {installFoundationBridge} from './bedrock/foundation-bridge.js';
import {installExtensionFurniture,registerExtensionFurnitureComponents,extensionFurnitureDiagnostics} from './bedrock/extension-furniture.js';
import {registerFamilyDisplays} from './familyDisplayRules.js';
import {registerFurnitureComponents,installFurnitureEvents,furnitureDiagnostics} from './bedrock/furniture.js';
import {registerDecorationComponents,installDecorationEvents,decorationDiagnostics} from './bedrock/decorations.js';
import {registerWritingBoardComponents,installWritingBoardEvents,WRITING_BOARD_DIAGNOSTICS} from './bedrock/writing-boards.js';
import {combatDiagnostics} from './bedrock/combat-effects.js';
import {installCustomEffects,customEffectDiagnostics} from './bedrock/custom-effects.js';
import {potionDiagnostics,potionCapabilities} from './bedrock/potions.js';
import {nativeUseDiagnostics} from './bedrock/mixology.js';
import {immersionDiagnostics} from './bedrock/immersion.js';
import {system,world,ItemTypes,ItemStack,ScriptEventSource} from '@minecraft/server';
import {ExtensionRegistry} from './core/registry.js';
import {installedBarrelRecipeSources} from './core/installed-recipe-sources.js';
import {installFoodCatalogPublisher} from './core/food-catalog-publisher.js';
import {cacheItemDefinitionTags,cacheNativeItemDefinitionExists} from './core/util.js';
import {BUILTIN_RECIPES} from './data/recipes.js';
import {FLUIDS} from './data/fluids.js';
import {GUIDE_PAGES} from './data/guide-pages.js';
import {installExtensionHost} from './bedrock/extension-host.js';
import {setRegistry,registerMachineComponents,installMachineEvents,diagnostics as machineDiagnostics} from './bedrock/machines.js';
import {registerCultivation,installCultivation} from './bedrock/cultivation.js';
import {registerBottleComponents,installBottleEvents} from './bedrock/bottles.js';
import {registerHolderComponents,installHolderEvents,holderDiagnostics} from './bedrock/holder.js';
import {registerTiltedRackComponents,installTiltedRackEvents,tiltedRackDiagnostics} from './bedrock/tilted-rack.js';
import {registerCircularRackComponents,installCircularRackEvents,circularRackDiagnostics} from './bedrock/circular-rack.js';
import {registerBarCabinetComponents,installBarCabinetEvents,barCabinetDiagnostics} from './bedrock/bar-cabinet.js';
import {registerCellarCabinetComponents,installCellarCabinetEvents,cellarCabinetDiagnostics} from './bedrock/cellar-cabinet.js';
import {registerDrinkEffects,effectDiagnostics} from './bedrock/drink-effects.js';
import {installInstantEffects,instantEffectDiagnostics} from './bedrock/instant-effects.js';
import {installStorageProjectileEvents,storageProjectileDiagnostics} from './bedrock/storage-projectile.js';
import {EFFECT_PAGES} from './data/effect-pages.js';
import {SHAKER_RECIPES} from './data/mixology.js';
import {MIXOLOGY_PAGES} from './data/mixology-pages.js';
import {setMixologyRegistry,registerMixologyComponents,installMixologyEvents,mixologyDiagnostics} from './bedrock/mixology.js';
import {installCookeryGuidePublisher} from './core/cookery-guide-publisher.js';
import {buildCookeryGuidePayload,prepareCookeryGuidePayload} from './data/cookery-guide-payload.js';
import {installJavaItemUseOnEvents} from './bedrock/java-placement-router.js';
import {registerTapSourceComponents,installTapSourceEvents} from './bedrock/tap-sources.js';
import {installVanillaBottleDisplayEvents,registerVanillaBottleDisplayComponents} from './bedrock/vanilla-bottle-displays.js';
import {installDisplayProjectileEvents,displayProjectileDiagnostics} from './bedrock/display-projectiles.js';
import {installQualityTooltipEvents,qualityTooltipDiagnostics} from './bedrock/quality-tooltip.js';

// R1 (behaviour-preserving): the import order above is deliberately unchanged so
// module evaluation order is identical. Only the body below is restructured:
// the two ordered phase tables replace ~40 hand-written calls, and the long
// one-line statements are formatted. Phase order is the original call order.

let registry,cookeryGuidePublisher;let cookeryReady=false,cookeryCapabilities=[];
let cookeryInitialization='pending',cookeryInitializationError;
let standaloneGuidePayload;
function getStandaloneGuidePayload(){
 if(!registry)return null;
 return standaloneGuidePayload??=buildCookeryGuidePayload(registry);
}
installNativeStoragePinning(()=>registry);
const LEGACY_GUIDES=new Set(['kaleidoscope_tavern:guidebook','kaleidoscope_tavern:recipe_book']);
installCookeryGuideEntry({system,world,
 available:player=>!!registry&&!hasStandaloneGuideSession(player.id),
 show:(player,options)=>showStandaloneGuide(player,getStandaloneGuidePayload,options),
 warn:error=>console.warn('[Tavern guide entrance] '+error),
});

// Phase 1 — custom component registration, run inside system.beforeEvents.startup.
// Each entry takes the startup event. Order matters only if a component depends on
// another being registered first; it is kept exactly as before.
const COMPONENT_REGISTRATIONS=[
 registerNaturalBreak,
 registerExtensionFurnitureComponents,
 registerFurnitureComponents,
 registerDecorationComponents,
 registerWritingBoardComponents,
 registerMachineComponents,
 registerMixologyComponents,
 registerCultivation,
 registerBottleComponents,
 registerTapSourceComponents,
 registerVanillaBottleDisplayComponents,
 registerHolderComponents,
 registerTiltedRackComponents,
 registerCircularRackComponents,
 registerBarCabinetComponents,
 registerCellarCabinetComponents,
 registerDrinkEffects,
];

// Phase 2 — event subscriptions, installed immediately at module load, no arguments.
// Note this order differs from Phase 1 (e.g. mixology before machines); both are
// preserved as-is until each dependency is understood and tested.
const EVENT_INSTALLERS=[
 installInstantEffects,
 installPickupOverflowEvents,
 installFurnitureEvents,
 installDecorationEvents,
 installWritingBoardEvents,
 installCustomEffects,
 installMixologyEvents,
 installEffectBar,
 installEffectIcons,
 installMachineEvents,
 installCultivation,
 installStorageProjectileEvents,
 installMolotovEvents,
 installTapSourceEvents,
 installHolderEvents,
 installTiltedRackEvents,
 installCircularRackEvents,
 installBarCabinetEvents,
 installCellarCabinetEvents,
 installBottleEvents,
 installVanillaBottleDisplayEvents,
 installDisplayProjectileEvents,
 installQualityTooltipEvents,
 installCreativePickEvents,
 installJavaItemUseOnEvents,
];

export function diagnosticSnapshot(){
 return {
  build:BUILD_VERSION,
  furniture:furnitureDiagnostics,
  extensionFurniture:extensionFurnitureDiagnostics,
  decorations:decorationDiagnostics,
  writingBoards:WRITING_BOARD_DIAGNOSTICS,
  sonic:combatDiagnostics,
  customEffects:customEffectDiagnostics,
  effectBar:effectBarDiagnostics,
  effectIcons:effectIconDiagnostics,
  potions:{...potionDiagnostics,capabilities:potionCapabilities()},
  nativeInput:nativeUseDiagnostics,
  immersion:immersionDiagnostics,
  feedback:feedbackDiagnostics,
  mixology:mixologyDiagnostics,
  drinkEffects:effectDiagnostics,
  instantEffects:instantEffectDiagnostics,
  storageProjectiles:storageProjectileDiagnostics,
  molotov:molotovDiagnostics,
  displayProjectiles:displayProjectileDiagnostics,
  qualityTooltip:qualityTooltipDiagnostics,
  creativePick:creativePickDiagnostics,
  cultivation:true,
  bottlePlacement:true,
  holderStorage:holderDiagnostics,
  tiltedRackStorage:tiltedRackDiagnostics,
  circularRackStorage:circularRackDiagnostics,
  barCabinetStorage:barCabinetDiagnostics,
  cellarCabinetStorage:cellarCabinetDiagnostics,
  storageHit:storageHitDiagnostics,
  nativeStoragePinning:nativeStoragePinningDiagnostics,
  artBaseline:'A17 (engine review pending)',
  cookeryManifestBound:false,
  cookeryHandshakeObserved:cookeryReady,
  cookeryCapabilities,
  cookeryInitialization:{state:cookeryInitialization,error:cookeryInitializationError},
  cookeryGuideChapter:cookeryGuidePublisher?.getStatus()??{active:false,disposed:false,hostReady:false,dirty:false,deliveryState:'initializing'},
  guideAuthority:'kaleidoscope_tavern:guidebook',
  cookeryGuideIntegration:true,
  standaloneGuide:standaloneGuideDiagnostics,
  legacyGuideAliases:true,
  extensions:registry?.list()??[],
  recipes:registry?.allRecipes().length??0,
  recentMachineErrors:machineDiagnostics.errors,
  pendingBarrelRecipeSources:registry?.pendingBarrelRecipeSources()??[],
  engineAcceptance:'NOT_RUN_BY_AUTHOR',
 };
}

export function migrateLegacyGuide(player,{slot=player?.selectedSlotIndex,expectedId}={}){
 // Preserve existing item/component IDs, but opening never consumes or replaces a book.
 const container=player?.getComponent?.('minecraft:inventory')?.container;
 if(!container||!Number.isInteger(slot)||player.selectedSlotIndex!==slot)return false;
 const held=container.getItem(slot),id=expectedId??held?.typeId;
 if(!LEGACY_GUIDES.has(id)||held?.typeId!==id)return false;
 if(player.isSneaking)void showEffectDetails(player);
 else void showStandaloneGuide(player,getStandaloneGuidePayload);
 return true;
}

world.afterEvents.playerLeave.subscribe(e=>clearStandaloneGuideSession(e.playerId));

system.beforeEvents.startup.subscribe(ev=>{
 for(const register of COMPONENT_REGISTRATIONS)register(ev);
 ev.itemComponentRegistry.registerCustomComponent('kaleidoscope_tavern:legacy_guide',{onUse:e=>{
  const slot=e.source?.selectedSlotIndex,expectedId=e.itemStack?.typeId;
  system.run(()=>migrateLegacyGuide(e.source,{slot,expectedId}));
 }});
});

for(const install of EVENT_INSTALLERS)install();

system.afterEvents.scriptEventReceive.subscribe(ev=>{
 if(ev.id==='kaleidoscope_cookery:api_ready'&&ev.sourceType===ScriptEventSource.Server){
  try{
   const p=JSON.parse(ev.message);
   cookeryReady=p.api===1;
   registerFamilyDisplays(p);
   cookeryCapabilities=Array.isArray(p.capabilities)?p.capabilities.filter(x=>typeof x==='string').slice(0,32):[];
  }catch{}
 }
},{namespaces:['kaleidoscope_cookery']});

function* initializeCookery(){
 try{
  cookeryInitialization='checking_items';
  // Resolve a known historical Java/Bedrock sugar-cane alias against the installed engine, not a guessed ID.
  const nativeItemExists=cacheNativeItemDefinitionExists(id=>ItemTypes.get(id));
  const native=id=>id==='minecraft:sugar_cane'&&!nativeItemExists(id)&&nativeItemExists('minecraft:reeds')?'minecraft:reeds':id;
  let checked=0;const recipes=[];
  for(const recipe of [...BUILTIN_RECIPES,...SHAKER_RECIPES]){
   if(recipe.kind==='barrel'){
    const ingredients=[];
    for(const slot of recipe.ingredients){const rows=[];for(const item of slot){rows.push(native(item));if(++checked%32===0)yield;}ingredients.push(rows);}
    recipes.push({...recipe,ingredients});
   }else recipes.push(recipe);
  }
  const missing=[];
  for(const r of recipes){
   const ids=r.kind!=='pressing'?[...r.ingredients.flat(),r.carrier,...(r.output.byQuality??[r.output.item])]:r.input;
   for(const id of ids){if(!nativeItemExists(id))missing.push(id);if(++checked%32===0)yield;}
  }
  if(missing.length)throw new Error('Missing required runtime items: '+[...new Set(missing)].join(', '));
  const nativeItemTags=cacheItemDefinitionTags(id=>new ItemStack(id,1).getTags());
  cookeryInitialization='preparing_registry';
  const startupRegistry=new ExtensionRegistry({
   recipes,
   pages:[...GUIDE_PAGES,...EFFECT_PAGES,...MIXOLOGY_PAGES],
   fluids:FLUIDS,
   itemExists:nativeItemExists,
   itemTags:nativeItemTags,
   expectedBarrelRecipeSources:installedBarrelRecipeSources(nativeItemExists),
   deferInitialRebuild:true,
  });
  yield* startupRegistry.prepareRebuild();
  registry=startupRegistry;
  setRegistry(registry);setMixologyRegistry(registry);
  const extensionFurniture=installExtensionFurniture(registry);
  installFoundationBridge(registry,extensionFurniture);installExtensionHost(registry);
  installFoodCatalogPublisher(system,registry,{nutritionFor:item=>{
   // Keep the owning stack alive while reading its native component.
   const stack=new ItemStack(item,1);
   return stack.getComponent('minecraft:food')?.nutrition??0;
  }});
  cookeryGuidePublisher=installCookeryGuidePublisher(system,()=>prepareCookeryGuidePayload(registry));
  startupRegistry.subscribe(()=>{
   standaloneGuidePayload=undefined;
   cookeryGuidePublisher.refresh();
  });
  cookeryGuidePublisher.refresh();
  system.sendScriptEvent('kaleidoscope_cookery:api_ping','{}');
  cookeryInitialization='ready';
  console.warn(`[Tavern C6] Standalone Tavern guide and optional Cookery chapter initialized. Public beta ${BUILD_VERSION}.`);
 }catch(e){cookeryInitialization='failed';cookeryInitializationError=String(e);console.error('[Tavern C6] Startup halted: '+e);}
}
system.runJob(initializeCookery());

export function runtimeRegistry(){return registry;}
