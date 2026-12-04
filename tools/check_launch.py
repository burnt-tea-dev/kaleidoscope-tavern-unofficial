#!/usr/bin/env python3
"""Source, native-resource and pure launch-rule checks; no player/world mocks."""
import argparse,hashlib,json,subprocess,sys
from pathlib import Path
from baseline_reference import previous_bytes,additions as baseline_additions
from reviewed_changes import validate_removals
from check_potion_bottle_visual import check as check_potion_visual, runtime_sources as potion_runtime_sources
from foundation.source_contract import check as check_foundation_sources, runtime_sources as foundation_runtime_sources
from current_extension_source_contract import check as check_extension_sources, runtime_sources as extension_runtime_sources
from board_font_contract import check as check_board_font, runtime_sources as board_font_sources, retired_sources as retired_font_sources
from creative.catalog import check_current as check_creative_sources, runtime_sources as creative_runtime_sources
from cultivation_source_contract import check as check_cultivation_sources, runtime_sources as cultivation_runtime_sources
from check_incense_surfaces import check as check_incense_sources, runtime_sources as incense_runtime_sources
from chalkboard_geometry import check as check_chalkboard, runtime_sources as chalkboard_runtime_sources
from machine_ingredient_geometry import check as check_pressing_geometry, runtime_sources as pressing_geometry_sources
from glowflower_source_contract import runtime_sources as glowflower_runtime_sources
from build_tavern_forms import CURRENT_FORM_SOURCES, check_or_write as check_current_forms
ROOT=Path(__file__).resolve().parents[1]
# These domains are maintained against their current contracts. Their behavior
# is no longer represented by reversing source changes to the launch baseline.
# The normal PR scripts job runs actual effect callbacks and capacity/reload
# scenarios; efficiency/foundation add clock and recipient coverage separately.
# This static command does not claim those behavior results.
EFFECT_SOURCES={'runtime/BP/scripts/bedrock/custom-effects.js',
                'runtime/BP/scripts/core/custom-effects.js'}
BARREL_SOURCES={f'runtime/RP/entity/runtime_barrel_ingredients_{slot}.entity.json' for slot in range(4)}|{
    'runtime/RP/render_controllers/runtime_barrel_ingredients.render_controllers.json'}
GUIDE_SOURCES={'runtime/BP/scripts/bedrock/standalone-guide.js',
    'runtime/BP/scripts/core/standalone-guide-model.js'} | CURRENT_FORM_SOURCES
def read(path):return json.loads(path.read_text(encoding='utf-8-sig'))
def sha(path):
    path=Path(path).resolve()
    return hashlib.sha256(previous_bytes(ROOT,path) if path.is_relative_to(ROOT) else path.read_bytes()).hexdigest()


def check_sandwich_board_geometry():
    """Verify the placed board models and return the superseded full rotations."""
    models = ROOT / 'runtime/RP/models/entity'
    retained, retired = set(), set()
    for path in sorted((ROOT / 'runtime/BP/blocks').glob('*_sandwich_board.json')):
        style = path.stem.removesuffix('_sandwich_board')
        block = read(path)['minecraft:block']
        states = block['description']['states']
        assert states['kaleidoscope_tavern:half'] == [0, 1], path
        assert states['kaleidoscope_tavern:rotation'] == list(range(16)), path
        permutations = {row['condition']: row['components'] for row in block['permutations']}
        assert len(permutations) == len(block['permutations']) == 17, path
        lower = "q.block_state('kaleidoscope_tavern:half') == 0"
        assert 'minecraft:transformation' not in block['components'], path
        upper = permutations["q.block_state('kaleidoscope_tavern:half') == 1"]
        assert upper['minecraft:geometry']['identifier'] == 'geometry.kt_runtime.board_blank', path
        assert 'minecraft:transformation' not in upper, path
        for rotation in states['kaleidoscope_tavern:rotation']:
            condition = lower + f" && q.block_state('kaleidoscope_tavern:rotation') == {rotation}"
            components = permutations[condition]
            for component in ('minecraft:collision_box', 'minecraft:selection_box'):
                box = components.get(component, block['components'][component])
                assert box == {'origin': [-6, 0, -6], 'size': [12, 16, 12]}, path
            base = rotation % 4
            identifier = f'geometry.kt_java.sandwich_{style}_{base}'
            assert components['minecraft:geometry']['identifier'] == identifier, path
            block_yaw = components.get('minecraft:transformation', {})
            if rotation < 4:
                assert 'minecraft:transformation' not in components, path
                model = models / f'java_sandwich_{style}_{base}.geo.json'
                retained.add(model)
                geometry, = read(model)['minecraft:geometry']
                assert geometry['description']['identifier'] == identifier, model
                assembly = next(bone for bone in geometry['bones'] if bone['name'] == 'assembly')
                assert assembly['pivot'] == [0, 0, 0] and assembly['rotation'] == [0, base * 22.5, 0], model
            else:
                # Geometry bones use the opposite Y sign to block transforms.
                assert block_yaw == {'rotation': [0, (-(rotation - base) * 22.5) % 360, 0]}, path
                retired.add((models / f'java_sandwich_{style}_{rotation}.geo.json').relative_to(ROOT).as_posix())
    assert len(retained) == 56 and set(models.glob('java_sandwich_*.geo.json')) == retained
    return retired


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--java-source',type=Path)
    parser.add_argument('--baseline',type=Path)
    args=parser.parse_args()
    incense_sources=incense_runtime_sources()
    incense_contract=check_incense_sources(ROOT,args.java_source)
    pressing_sources=pressing_geometry_sources()
    pressing_contract=check_pressing_geometry(ROOT)
    glowflower_sources=glowflower_runtime_sources()
    chalkboard_sources=chalkboard_runtime_sources()
    chalkboard_contract=check_chalkboard(ROOT)
    sandwich_board_retired=check_sandwich_board_geometry()
    cultivation_sources=cultivation_runtime_sources()
    cultivation_contract=check_cultivation_sources(ROOT,args.java_source)
    potion_sources=potion_runtime_sources()
    potion_contract=check_potion_visual(args.java_source)
    foundation_sources=foundation_runtime_sources()
    foundation_contract=check_foundation_sources(ROOT)
    extension_sources=extension_runtime_sources()
    extension_contract=check_extension_sources(ROOT)
    font_contract=check_board_font(ROOT)
    font_sources=board_font_sources(ROOT)
    font_retired=retired_font_sources(ROOT)
    creative_sources=creative_runtime_sources()
    creative_contract=check_creative_sources(ROOT,args.java_source)
    check_current_forms()
    for name in GUIDE_SOURCES:
        path=ROOT/name
        assert path.is_file() and not path.is_symlink(),('Missing current guide owner',name)
    guide_ledger=read(ROOT/'data/baseline-reconciliation.json')
    for section in ('files','reviewedFunctionalDeltas'):
        assert not GUIDE_SOURCES & set(guide_ledger.get(section,{})),'Current guide owner returned to a historical postimage guard'
    for layer in guide_ledger.get('reviewedFunctionalDeltaLayers',[]):
        assert not GUIDE_SOURCES & set(layer['files']),'Current guide owner returned to a reverse delta'
    ref=read(ROOT/'data/launch-repair-reference.json')
    for section in ('reviewedChanges','newRuntimeFiles'):
        ref[section]={name:row for name,row in ref[section].items() if name not in creative_sources}
    # Validate the current catalogue/material/animation outputs once here. The
    # foundation CI job separately exercises the actual adapter and ice -> sugar
    # transition with barrel-materials.test.mjs; neither is a client render test.
    subprocess.run([sys.executable,str(ROOT/'tools/build_barrel_materials.py'),'--check'],cwd=ROOT,check=True)
    assert ref['rules']['tipsy']['visualFixAccepted'] is False
    verified=0
    if args.java_source:
        for name,digest in ref['javaSources'].items():
            raw=(args.java_source/name).read_bytes().replace(b'\r\n',b'\n')
            assert hashlib.sha256(raw).hexdigest()==digest,('Java source mismatch',name)
            verified+=1
    removed=validate_removals(ROOT,ref)
    for name,row in ref['reviewedChanges'].items():
        assert sha(ROOT/name)==row['after'],('Audited source mutated',name)
        assert row['before']!=row['after'] and row['reason']
        if args.baseline:
            from creative.historical import LegacyMenuProjection
            assert sha(args.baseline/name)==row['before'],('Incorrect before hash',name)
            assert hashlib.sha256(LegacyMenuProjection(args.baseline).read_bytes(args.baseline/name)).hexdigest()==row['beforeProjected'],('Incorrect projected hash',name)
    for name,digest in ref['newRuntimeFiles'].items():assert sha(ROOT/name)==digest,('New runtime file differs',name)
    for name in baseline_additions(ROOT):
        if name not in removed:ref['newRuntimeFiles'][name]=sha(ROOT/name)
    for name,row in removed.items():
        assert name not in ref['reviewedChanges'] and name not in ref['newRuntimeFiles']
        added_then_removed=row['before'] is None and row['beforeProjected'] is None
        if args.baseline:
            if added_then_removed:
                assert not (args.baseline/name).exists(),('Removed addition existed in baseline',name)
            else:
                from creative.historical import LegacyMenuProjection
                assert sha(args.baseline/name)==row['before'],('Incorrect removal before hash',name)
                assert hashlib.sha256(LegacyMenuProjection(args.baseline).read_bytes(args.baseline/name)).hexdigest()==row['beforeProjected']
    unchanged=0
    if args.baseline:
        retired_sources=set(removed)|font_retired|sandwich_board_retired
        old_names={p.relative_to(args.baseline).as_posix() for p in (args.baseline/'runtime').rglob('*') if p.is_file()}
        new_names={p.relative_to(ROOT).as_posix() for p in (ROOT/'runtime').rglob('*') if p.is_file()}
        assert new_names==(old_names|set(ref['newRuntimeFiles'])|potion_sources|foundation_sources|extension_sources|font_sources|creative_sources|cultivation_sources|incense_sources|pressing_sources|chalkboard_sources|glowflower_sources|GUIDE_SOURCES)-retired_sources,'Unlisted runtime addition or removal'
        assert (EFFECT_SOURCES|BARREL_SOURCES|potion_sources|foundation_sources|extension_sources|font_sources|creative_sources|cultivation_sources|incense_sources|pressing_sources|chalkboard_sources|glowflower_sources|GUIDE_SOURCES)<=new_names,'Missing current-contract source'
        for old in (args.baseline/'runtime').rglob('*'):
            if not old.is_file():continue
            name=old.relative_to(args.baseline).as_posix()
            if name not in ref['reviewedChanges'] and name not in retired_sources and name not in (EFFECT_SOURCES|BARREL_SOURCES|potion_sources|foundation_sources|extension_sources|font_sources|creative_sources|cultivation_sources|incense_sources|pressing_sources|chalkboard_sources|glowflower_sources|GUIDE_SOURCES):
                assert previous_bytes(ROOT,ROOT/name)==old.read_bytes(),('Unreviewed existing-runtime change',name)
                unchanged+=1
    components=read(ROOT/'runtime/BP/items/molotov.json')['minecraft:item']['components']
    use=components['minecraft:throwable']
    assert components['minecraft:use_animation']=='spear'
    assert use['min_draw_duration']==.5 and use['max_draw_duration']==3600
    assert use['scale_power_by_draw_duration'] is False
    assert use['launch_power_scale']==1 and use['max_launch_power']==1
    assert components['minecraft:use_modifiers']['use_duration']==3600
    assert components['minecraft:projectile']['projectile_entity']=='kaleidoscope_tavern:thrown_molotov'
    definition=read(ROOT/'runtime/BP/entities/thrown_molotov.json')['minecraft:entity']
    c=definition['components'];p=c['minecraft:projectile']
    assert p['anchor']=='eye_height' and p['offset']==[0,-.1,0]
    assert p['power']==.8 and p['gravity']==.03 and p['inertia']==.99 and p['liquid_inertia']==.8
    assert p['uncertainty_base']==1 and p['uncertainty_multiplier']==0
    assert p['shoot_target'] is False and p['angle_offset']==0
    assert 'catch_fire' not in p and p.get('on_hit',{})=={}
    assert 'minecraft:timer' not in c
    assert not any('minecraft:instant_despawn' in x for x in definition.get('component_groups',{}).values())
    projectile=(ROOT/'runtime/BP/scripts/bedrock/storage-projectile.js').read_text()
    assert projectile.count('.shoot(velocity,{uncertainty:0})')==2 and 'runTimeout' not in projectile
    assert 'getAABB()' in projectile and 'splashTicks' in projectile and 'dispatchInstantHealth' in projectile
    assert 'instantHealthDelta' not in projectile
    assert projectile.count('rowsPayload(itemId,rng)')==2 # definition and one launch call
    assert 'rowsPayload(itemId,rng)' not in projectile[projectile.index('export function resolveThrownDrinkImpact'):]
    for filename,family in [('holder.js','holder'),('tilted-rack.js','tilted_rack')]:
        text=(ROOT/'runtime/BP/scripts/bedrock'/filename).read_text()
        assert f"return rackLaunch(block.location,block.permutation.getState(FACING)??0,'{family}',rng());" in text
        assert 'onRedstoneUpdate:e=>routeStatefulStorageRedstone' in text
    router=(ROOT/'runtime/BP/scripts/bedrock/stateful-storage-router.js').read_text()
    assert 'event?.firstUpdate===true' in router and 'now<=0||previous>0' in router
    assert "if(bottle.base==='empty_bottle')return {status:'NON_DRINK'" in router
    assert "if(bottle.base!=='molotov')try{block.dimension.playSound" in router
    assert router.index('projectile=spawn(')<router.index('store.save(key,next,state.revision)')
    assert 'projectile?.remove()' in router and 'store.restore(key,raw)' in router
    impact=(ROOT/'runtime/BP/scripts/bedrock/molotov.js').read_text()
    taps=(ROOT/'runtime/BP/scripts/bedrock/tap-sources.js').read_text()
    assert 'projectileHitBlock' not in taps and 'projectileHitEntity' not in taps
    assert impact.count('.subscribe(resolveMolotovImpact)')==2
    assert 'entity.setDynamicProperty(RESOLVED,true)' in impact
    assert 'igniteMolotov(entity.dimension,{...entity.location})' in impact
    # The exact-count private emitters replace vanilla Bedrock approximations.
    assert "emitBurst(dimension,location,'molotov_flame')" in impact
    assert "emitBurst(dimension,location,'molotov_smoke')" in impact
    contracts=json.loads(subprocess.check_output(['node','--input-type=module','-e',"import {EFFECT_BURSTS} from './runtime/BP/scripts/core/effect-feedback.js'; console.log(JSON.stringify(EFFECT_BURSTS));"],cwd=ROOT,text=True))
    for key,particle,count in [('molotov_flame','flame',30),('molotov_smoke','smoke',20)]:
        assert contracts[key]=={'particle':particle,'count':count,'offset':[0,.5,0],'spread':[3,1,3],'speed':.1}
    assert 'spawnEntity(' not in impact and 'setItem(' not in impact and 'applyImpulse(' not in impact
    entrypoint=json.loads(subprocess.check_output(['node','tools/runtime-entrypoint.mjs'],cwd=ROOT,text=True))
    assert entrypoint['installers'].count('installMolotovEvents')==1
    tipsy=(ROOT/'runtime/BP/scripts/bedrock/tipsy-visual.js').read_text()
    assert 'track.failed' not in tipsy and 'track.retryAt=now+' in tipsy
    assert 'exactJavaRoll:false' in tipsy and 'clientConfirmed:false' in tipsy
    assert 'serverReadbackIsNotCameraProof:true' in tipsy
    assert 'setRotation(step.rotation)' in tipsy # existing yaw adapter only; NOT acceptance
    for forbidden in ('.teleport(','.setCamera(','.addShake(','.stopShaking(','Math.random(','.addEffect('):
        assert forbidden not in tipsy,('Unreviewed Tipsy substitute',forbidden)
    assert not (ROOT/'runtime/RP/entity/player.entity.json').exists()
    text=(ROOT/'runtime/BP/functions/kt_tipsy_diagnose.mcfunction').read_text()
    assert 'scriptevent ' in text and all(not line.startswith(('give ','effect ','camera ','tp ')) for line in text.splitlines())
    pure=json.loads(subprocess.check_output(['node','tools/check_launch_rules.mjs'],cwd=ROOT,text=True))
    version=read(ROOT/'release.json')['version']
    report={'version':version,'baseline':ref['baselineCommit'],'javaSourceFilesVerified':verified,
        'reviewedChanges':sorted(ref['reviewedChanges']),'reviewedRemovals':sorted(removed),'unchangedExistingRuntimeFiles':unchanged if args.baseline else None,
        'currentContracts':{'barrelResources':{'sources':sorted(BARREL_SOURCES),'generatedResources':'passed','adapterScenarios':'separate foundation CI; not run by this command'},
                            'foundation':foundation_contract,
                            'extensions':extension_contract,
                            'boardFont':{**font_contract,'retiredAtlases':sorted(font_retired)},
                            'cultivation':cultivation_contract,
                            'pressingGeometry':pressing_contract,
                            'chalkboardGeometry':chalkboard_contract,
                            'incenseResources':incense_contract,
                            'creativeCatalog':creative_contract,
                            'guide':{'sources':sorted(GUIDE_SOURCES),'behaviorAndResources':'actual standalone-guide.test.mjs, presentation-settings.test.mjs and check_guide.mjs in the existing package suite; not run by this static command'},
                            'potionVisual':{**potion_contract,'sources':sorted(potion_sources),'adapterScenarios':'separate foundation CI; not run by this command'},
                            'customEffects':{'sources':sorted(EFFECT_SOURCES),'behaviorScenarios':'normal PR scripts plus separate efficiency/foundation CI; not run by this command'}},
        'pureRules':pure,'nativeMolotovResources':'source/schema aligned; device acceptance pending',
        'tipsyCameraOnlyRoll':'NOT_RESTORED','tipsyChanges':'diagnostics, immediate status hook and bounded transient-error retry only',
        'bdsTest':'NOT_RUN','clientTest':'NOT_RUN','simulatedPlayerTests':False,'limits':ref['limits']}
    output=ROOT/f'docs/LAUNCH-VALIDATION-{version}.json'
    # A reduced local check must not overwrite evidence from verified Java and
    # pinned baseline inputs. Its narrower result is still printed explicitly.
    if args.java_source or args.baseline or not output.exists():output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':main()
