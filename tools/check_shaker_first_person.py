"""Resource/pose checks only; these do not simulate a player or prove rendering."""
from pathlib import Path
import json,math

def check(root):
    data=json.loads((root/'runtime/RP/animations/runtime_shaker.animation.json').read_text())['animations']
    shake=data['animation.kt_mixology.player_shake']
    assert not shake.get('override_previous_animation',False), 'Must not reset the first-person arm'
    rotations=shake['bones']['rightarm']['rotation']
    left=data['animation.kt_mixology.player_shake_left']
    assert not left.get('override_previous_animation',False)
    assert set(left['bones'])=={'leftarm'}, 'An offhand use must not pose the other arm'
    left_rotations=left['bones']['leftarm']['rotation']
    assert len(rotations)==len(left_rotations)==3
    assert data['animation.kt_mixology.player_idle_left']=={'animation_length':.05,'bones':{'leftarm':{'rotation':[0,0,0]}}}
    # Evaluate the exact shipped restricted expressions, not an independent target implementation.
    def evaluate(expr,first,seconds,current):
        if isinstance(expr,(int,float)):return expr
        guard,branches=expr.split(' ? ');yes,no=branches.split(' : ')
        assert guard=='v.is_first_person'
        expression=(yes if first else no).replace('q.life_time','seconds').replace('math.sin','sin_degrees').replace('this','current')
        return eval(expression,{'__builtins__':{}},{'seconds':seconds,'current':current,'sin_degrees':lambda x:math.sin(math.radians(x))})
    cases=0
    for tick in range(112):
        seconds=tick/20
        for pose in ([0,0,0],[27,-39,-159],[-90,40,10]):
            # Java modifies X/Z, leaving the existing arm Y rotation intact.
            for channels,sign in [(rotations,1),(left_rotations,-1)]:
                target=[-112.5-sign*45*math.sin(tick*1.5),pose[1],-9*sign]
                for axis,expr in enumerate(channels):
                    assert evaluate(expr,True,seconds,pose[axis])==0
                    assert math.isclose(pose[axis]+evaluate(expr,False,seconds,pose[axis]),target[axis],abs_tol=1e-9)
                    cases+=1
    geometry=json.loads((root/'runtime/RP/models/entity/runtime_shaker_held.geo.json').read_text())['minecraft:geometry'][0]
    bones={b['name']:b for b in geometry['bones']}
    assert bones['grip']['binding']=='q.item_slot_to_bone_name(c.item_slot)'
    assert bones['grip']['pivot']==[0,24,0]
    variants=list((root/'runtime/RP/attachables').glob('shaker*.attachable.json'))
    assert len(variants)==3
    for path in variants:
        description=json.loads(path.read_text())['minecraft:attachable']['description']
        assert description['geometry']['default']==geometry['description']['identifier'],path
        assert description['animations']=={alias+suffix:'animation.kt_mixology.'+alias+suffix for suffix in ('','_left') for alias in ('hold_first','hold_third','shake_first')},path
        for animation in description['animations'].values():
            assert animation in data,path
            assert set(data[animation]['bones'])<=set(bones),path
    assert not (root/'runtime/RP/animations/runtime_shaker_pour.animation.json').exists()
    assert not (root/'runtime/RP/entity/player.entity.json').exists()
    patch=root/'integrations/shaker-first-person/RP/animations/runtime_shaker.animation.json'
    assert not patch.exists(), 'Integrated first-person repair must not ship a shadowing overlay'
    return {'poseCases':cases,'firstPersonArmDelta':0,'thirdPersonArmPosePreserved':True,'clientTested':False,'simulatedPlayers':False}

if __name__=='__main__':print(json.dumps(check(Path(__file__).resolve().parents[1]),ensure_ascii=False))
