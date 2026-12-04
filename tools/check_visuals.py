#!/usr/bin/env python3
"""Static image, PBR, locale and camera-wiring regression checks. No game mocks."""
from pathlib import Path
from collections import Counter, defaultdict
import hashlib
import json
import re
import subprocess
import struct
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
RT=ROOT/'runtime'
RP=RT/'RP'
MASKS=ROOT/'data/pbr-emission-masks.json'

def read(path):return json.loads(path.read_text(encoding='utf-8-sig'))

def signature_icons():
    # TGA alpha 3 is untinted glass; alpha 255 is tintable liquid.
    base = RP / 'textures/kaleidoscope_tavern_jar/item/signature_cocktail'
    glass = Image.open(base.with_suffix('.png')).convert('RGBA')
    liquid = Image.open(base.with_name(base.name + '_tint.png')).convert('RGBA')
    if glass.size != liquid.size or glass.size != (16, 16):
        raise ValueError('Unexpected Java signature icon layers')
    default = glass.copy()
    dyed = Image.new('RGBA', glass.size, (0, 0, 0, 0))
    for y in range(glass.height):
        for x in range(glass.width):
            r, g, b, a = glass.getpixel((x, y))
            lr, lg, lb, la = liquid.getpixel((x, y))
            if a:
                dyed.putpixel((x, y), (r, g, b, 3))
            if la:
                gray = round((lr + lg + lb) / 3)
                dyed.putpixel((x, y), (gray, gray, gray, 255))
                default.putpixel((x, y), (round(gray/3), round(gray/3), gray, 255))
    return default, dyed


def texture_references():
    refs = defaultdict(set)
    def walk(value, source):
        if isinstance(value, dict):
            for v in value.values(): walk(v, source)
        elif isinstance(value, list):
            for v in value: walk(v, source)
        elif isinstance(value, str) and value.startswith('textures/') and ' ' not in value:
            refs[value].add(source)
    paths = [RP/'textures'/x for x in ('terrain_texture.json', 'item_texture.json', 'flipbook_textures.json')]
    for folder in ('entity', 'attachables'):
        paths += sorted((RP/folder).rglob('*.json'))
    for p in paths: walk(read(p), str(p.relative_to(RP)))
    for p in RP.rglob('*.texture_set.json'):
        name=str(p.relative_to(RP)).removesuffix('.texture_set.json')
        if name not in refs: refs[name].add(str(p.relative_to(RP)))
    return refs


def resolve(name):
    path = RP/name
    if path.suffix in ('.png', '.tga', '.jpg', '.jpeg'):
        return path if path.is_file() else None
    # Native extension precedence; don't silently inspect a shadowed PNG.
    return next((path.with_suffix(ext) for ext in ('.tga', '.png', '.jpg', '.jpeg') if path.with_suffix(ext).is_file()), None)


def profile(name):
    if '/sofa/' in name or '/bar_stool/' in name or 'bar_stool_' in name:
        return 'fabric_or_mixed_seating', 230
    if any(x in name for x in ('barrel', 'pressing_tub', 'bar_counter', 'bar_cabinet', 'sandwich_board', 'wooden')):
        return 'wood_or_mixed_furniture', 220
    if any(x in name for x in ('grape', 'crop', 'leaves', 'fruit')):
        return 'plant_or_ingredient', 215
    if '/signature/' in name or any(x in name for x in ('cocktail', 'juice', 'wine', 'whiskey', 'champagne', 'vodka', 'rum', 'brandy')):
        return 'liquid_or_bottle_atlas', 170
    if 'empty_glassware' in name:
        return 'non_emissive_glass', 150
    return 'mixed_surface_non_metal', 200


def emission_signature(image):
    return (image.size, hashlib.sha256(image.tobytes()).hexdigest())


def emission_masks():
    exact = {}; by_image = {}
    for row in read(MASKS)['masks']:
        exact[row['texture']] = row
        key = (Path(row['texture']).name, tuple(row['size']), row['rgba_sha256'])
        if key in by_image:
            assert (by_image[key]['runs'], by_image[key]['emissive']) == (row['runs'], row['emissive'])
        by_image[key] = row
    return exact, by_image


def audit_materials():
    exact, by_image = emission_masks()
    report = {'schema':1, 'visual_acceptance':'pending_real_client', 'materials':[], 'excluded':[], 'external':[], 'errors':[]}
    handled = set()
    for name, origins in sorted(texture_references().items()):
        if name.startswith(('textures/board_font/', 'textures/ui/', 'textures/particle/', 'textures/misc/')):
            report['excluded'].append({'texture':name, 'reason':'glyph/UI/particle/glint: not a PBR surface'})
            continue
        path = resolve(name)
        if path is None:
            report['external'].append({'texture':name, 'references':sorted(origins)})
            continue
        stem = path.with_suffix('')
        rel = str(stem.relative_to(RP))
        if rel in handled: continue
        handled.add(rel)
        if path.suffix == '.tga' and stem.name == 'icon_dyed':
            report['excluded'].append({'texture':name, 'reason':'native inventory dye-mask alpha semantics; intentionally no texture_set'})
            continue
        image = Image.open(path).convert('RGBA')
        category, roughness = profile(rel)
        # Propagate verified masks to duplicate block/held atlases only. A drink
        # named "sunset_glow" does not become emissive just because of its name.
        fixture = ('/block/deco/string_lights/' in rel or stem.name in ('bell_pendant_lamp','blue_pendant_lamp','yellow_pendant_lamp','glassware_holder','circular_rack','molotov','glow_berries_juice_still','glow_berries_juice_flow'))
        row = exact.get(rel)
        if row is None and fixture: row = by_image.get((stem.name, *emission_signature(image)))
        expected = {'format_version':'1.16.100','minecraft:texture_set':{'color':stem.name}}
        channel = expected['minecraft:texture_set']
        emissive = 0
        if row:
            assert emission_signature(image) == (tuple(row['size']),row['rgba_sha256']), (rel,'source art changed; review emission mask')
            emissive = row['emissive']
            pixels = [(0,0,roughness)]*(image.width*image.height)
            for start,length in row['runs']:
                for i in range(start,start+length):
                    assert image.getpixel((i%image.width,i//image.width))[3]>0, (rel,'emission outside visible art')
                    pixels[i]=(0,emissive,roughness)
            mer=Image.new('RGB',image.size);mer.putdata(pixels)
            mer_path=stem.with_name(stem.name+'_mer').with_suffix('.png')
            channel['metalness_emissive_roughness']=mer_path.stem
            if not mer_path.exists() or Image.open(mer_path).convert('RGB').tobytes()!=mer.tobytes():report['errors'].append(f'MER mismatch: {rel}')
        else:
            channel['metalness_emissive_roughness']=[0,0,roughness]
        target=stem.with_suffix('.texture_set.json')
        if not target.exists() or read(target)!=expected:report['errors'].append(f'Texture set mismatch/missing: {rel}')
        report['materials'].append({'texture':rel,'size':list(image.size),'profile':category,'metalness':0,'emissive_max':emissive,'roughness':roughness,'references':sorted(origins)})
    # Obsolete erroneous map is neutralized too, even though the new set uses a
    # uniform value. It must not retain a glowing glass mask for future tools.
    obsolete=RP/'textures/kaleidoscope_tavern/block/mixology/empty_glassware_mer.png'
    if obsolete.exists():
        old=Image.open(obsolete);neutral=Image.new('RGB',old.size,(0,0,150))
        if old.convert('RGB').tobytes()!=neutral.tobytes():report['errors'].append('stale emissive empty_glassware_mer')
    report['summary']={'surfaces':len(report['materials']),'emissive_surfaces':sum(x['emissive_max']>0 for x in report['materials']),'excluded':len(report['excluded']),'external_references':len(report['external']),'errors':len(report['errors'])}
    return report



def main():
    result=audit_materials()
    assert not result['errors'],result['errors']
    allowed_external={'blue_ice','dirt','ice','ice_packed','stone','apple','blaze_powder','book_normal','book_writable','dye_powder_glow','glow_berries','glowstone_dust','gold_nugget','gunpowder','honeycomb','iron_nugget','pink_petals','potato','redstone_dust','reeds','rotten_flesh','sugar','sweet_berries','wheat'}
    # Exact reviewed external paths, independently evidenced by the source catalogue.
    barrel_external={r['texture'] for r in read(ROOT/'data/barrel-materials.json')['materials'] if r['source'] in {'mojang-bedrock-samples','cookery-1.0.8-file8983314'}}
    for row in result['external']:
        name=row['texture'];assert name in barrel_external or (name.startswith(('textures/items/','textures/blocks/')) and name.rsplit('/',1)[-1] in allowed_external),('missing custom texture',name)
    for p in RP.rglob('*.texture_set.json'):
        d=read(p)['minecraft:texture_set'];assert 'color' in d
        assert not ('normal' in d and 'heightmap' in d)
        assert not ('metalness_emissive_roughness' in d and 'metalness_emissive_roughness_subsurface' in d)
        color=p.parent/(d['color']+'.png');assert color.is_file(),(p,color)
        image=Image.open(color).convert('RGBA')
        mer=d['metalness_emissive_roughness']
        if isinstance(mer,str):
            mer_image=Image.open(p.parent/(mer+'.png'))
            assert mer_image.mode=='RGB' and mer_image.size==image.size
            assert max(mer_image.getchannel('G').getextrema())<=48,(p,'excessive/unreviewed emission')
            for rgba, rgb in zip(image.getdata(),mer_image.getdata()):
                assert rgba[3]!=0 or rgb[1]==0,(p,'transparent texel emits')
        else:
            assert len(mer)==3 and mer[0]==0 and mer[1]==0 and 150<=mer[2]<=230,(p,mer)
    default,dyed=signature_icons()
    actual=Image.open(RP/'textures/kt_runtime/signature/icon_dyed.tga').convert('RGBA')
    assert actual.size==(16,16) and actual.tobytes()==dyed.tobytes()
    assert Counter(actual.getchannel('A').getdata())=={0:181,3:57,255:18}
    actual_default=Image.open(RP/'textures/kt_runtime/signature/icon_default.png').convert('RGBA')
    assert actual_default.tobytes()==default.tobytes()
    header=(RP/'textures/kt_runtime/signature/icon_dyed.tga').read_bytes()[:18]
    assert header[2]==2 and header[16]==32 and header[17]&15==8
    assert struct.unpack_from('<HH',header,12)==(16,16)
    atlas=read(RP/'textures/item_texture.json')['texture_data']
    assert atlas['kt_c3_signature_cocktail']['textures']=='textures/kt_runtime/signature/icon_default'
    assert atlas['kt_signature_dyed']['textures']=='textures/kt_runtime/signature/icon_dyed.tga'
    item=read(RT/'BP/items/signature_cocktail.json')['minecraft:item']['components']
    assert item['minecraft:icon']['textures']=={'default':'kt_c3_signature_cocktail','dyed':'kt_signature_dyed'}
    assert item['minecraft:dyeable']['default_color']=='#5555ff'
    assert not (RP/'textures/kt_runtime/signature/icon_dyed.texture_set.json').exists()
    names=read(ROOT/'data/native-effect-names.json')
    locale_counts={}
    for locale in ('en_US','zh_CN','zh_TW'):
        lines=(RP/'texts'/f'{locale}.lang').read_text(encoding='utf-8').splitlines()
        keys=[line.split('=',1)[0] for line in lines if '=' in line and not line.startswith('#')]
        assert len(keys)==len(set(keys)),(locale,'duplicate language key')
        assert all(f'effect.minecraft.{key}' in keys for key in names),(locale,'missing native effect alias')
        locale_counts[locale]=len(keys)
    core=(RT/'BP/scripts/core/quality-tooltip.js').read_text()
    assert "['I','II','III','IV','V','VI','VII','VIII','IX','X']" in core
    adapter=(RT/'BP/scripts/bedrock/tipsy-visual.js').read_text()
    assert not re.search(r'import\s*\{[^}]*CameraShakeType',adapter)
    assert 'tipsyYawStep(p.getRotation(),track.offset,target)' in adapter
    assert 'p.setRotation(step.rotation)' in adapter
    assert 'system.runInterval(tickTipsyVisuals,1)' in adapter
    assert 'InputPermissionCategory.Camera' in adapter and 'TIPSY_OPT_OUT_TAG' in adapter
    assert 'if(now<track.retryAt)' in adapter and 'stopIfEmpty()' in adapter
    for forbidden in ('camerashake','.addShake(','.stopShaking(','.setCamera(','.clear(','addEffect(','Math.random(','.teleport('):
        assert forbidden not in adapter,('global/destructive/false camera fallback',forbidden)
    assert not (RP/'entity/player.entity.json').exists()
    for p in (RT/'BP/scripts').rglob('*.js'):
        subprocess.run(['node','--check',str(p)],check=True,capture_output=True)
        for relative in re.findall(r"(?:from\s+|import\s*)['\"](\.[^'\"]+)['\"]",p.read_text()):
            assert (p.parent/relative).is_file(),(p,relative)
    for p in RT.rglob('*.json'):read(p)
    subprocess.run(['node',str(ROOT/'tools/check_visual_rules.mjs')],cwd=ROOT,check=True)
    report={'staticVisualChecks':'passed','materials':result['summary'],'dyedIconAlphaCounts':{'transparent':181,'untintedGlass':57,'tintableLiquid':18},'localeKeys':locale_counts,'minecraftClientTested':False,'bdsTestedForThisRevision':False,'simulatedPlayerTestsRun':False}
    version=read(ROOT/'release.json')['version']
    (ROOT/f'docs/VISUAL-MATERIAL-AUDIT-{version}.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (ROOT/f'docs/VALIDATION-{version}-VISUAL.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))

if __name__=='__main__':main()
