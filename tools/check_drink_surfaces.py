#!/usr/bin/env python3
"""Verify all drink bindings, unchanged face artwork and no competing depths."""
import collections,hashlib,json,sys
from pathlib import Path
from drink_surface_math import conflicts,faces

def uv_inventory(doc):
 return collections.Counter(json.dumps([g['description']['identifier'],b['name'],f,uv],sort_keys=True) for g in doc['minecraft:geometry'] for b in g['bones'] for c in b.get('cubes',[]) if isinstance(c.get('uv'),dict) for f,uv in c['uv'].items())
def uv_digest(doc):return hashlib.sha256(json.dumps(sorted(uv_inventory(doc).items())).encode()).hexdigest()
def geometry_ids(root):
    ids=set();rp=root/'runtime/RP'
    for p in (root/'runtime/BP/blocks').glob('*.json'):
        if not p.stem.startswith(('cup_','bottle_')):continue
        block=json.loads(p.read_text())['minecraft:block']
        for comp in [block['components'],*[q['components'] for q in block.get('permutations',[])]]:
            geo=comp.get('minecraft:geometry');geo=geo.get('identifier') if isinstance(geo,dict) else geo
            if geo:ids.add(geo)
    for folder in ['entity','attachables']:
        for p in (rp/folder).glob('*.json'):
            if not any(k in p.stem for k in ('bottle','cabinet','rack','holder','thrown','signature','cup','molotov')):continue
            j=json.loads(p.read_text());desc=next(v['description'] for k,v in j.items() if k in ['minecraft:client_entity','minecraft:attachable'])
            ids.update(desc.get('geometry',{}).values())
    return ids


def check(root):
 ids=geometry_ids(root);count=0;face_count=0
 review=json.loads((root/'data/drink-surface-review.json').read_text())
 for p in (root/'runtime/RP/models').rglob('*.json'):
  doc=json.loads(p.read_text());selected=[g for g in doc.get('minecraft:geometry',[]) if g['description']['identifier'] in ids]
  if not selected:continue
  count+=len(selected);face_count+=sum(len(faces(g)) for g in selected)
  assert not any(conflicts(g) for g in selected),p
  row=review['files'].get(p.relative_to(root).as_posix())
  if row:
   assert hashlib.sha256(p.read_bytes()).hexdigest()==row['after'],('Unreviewed surface mutation',p)
   assert uv_digest(doc)==row['uvInventory'],('Face artwork changed',p)
 pair=[root/'runtime/RP/models/entity'/name for name in ['rig_signature_glass.geo.json','rig_signature_liquid.geo.json']]
 if all(p.exists() for p in pair):
  combined={'bones':[b for p in pair for b in json.loads(p.read_text())['minecraft:geometry'][0]['bones']]}
  assert not conflicts(combined), 'Signature glass/liquid render passes overlap'
 crops=[name for name,row in review['files'].items() if row.get('uvCropReview')]
 result={'geometriesChecked':count,'renderedFacesChecked':face_count,'remainingSameFacingDepthConflicts':0,'originalFaceUvsPreserved':not crops,'reviewedOccludedUvCrops':crops,'clientTest':False}
 print(json.dumps(result));return result
if __name__=='__main__':check(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parents[1])
