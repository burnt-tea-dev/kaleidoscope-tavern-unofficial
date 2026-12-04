"""Shared, configuration-driven primitives for the canonical update command.

Importing this module never contacts BSM or opens a world. The CLI configures it
before importing a stage; unit tests can replace all external operations.
"""
from pathlib import Path
import datetime
import hashlib
import importlib.util
import json
import os
import re
import runpy
import subprocess
import sys
import time
from urllib.parse import quote

ENTRY = Path(__file__).resolve().parents[1] / 'family_update.py'
MODULES = Path(__file__).resolve().parent
CURRENT_AUTHOR_PROFILES = ('current-author-curated', 'current-author-retained')
R = B = W = Q = T = LEASE = LOCK = PY = AUTHORIZATION = CONFIG_PATH = Path('.unconfigured')
C = R / 'release-candidate'
EXTENSION = None
SOURCES = {}
CONFIG = {}
G = {}
SERVER = OWNER = ''
NATIVE_PORT, SAVED_PORT = 23900, 23910
STARTUP_MARKERS = []
_api_request = None


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def configure(path):
    global CONFIG_PATH, CONFIG, R, B, W, Q, T, C, LEASE, LOCK, PY, AUTHORIZATION
    global SOURCES, EXTENSION, G, SERVER, OWNER, NATIVE_PORT, SAVED_PORT, STARTUP_MARKERS, _api_request
    CONFIG_PATH = Path(path).resolve()
    CONFIG = read(CONFIG_PATH)
    if CONFIG.get('schema') != 1:
        raise ValueError('Unsupported update configuration schema')
    if 'skip_world_backup' in CONFIG:
        raise ValueError('skip_world_backup is only valid inside staging_repair')
    if 'extension_hud_validation' in CONFIG:
        raise ValueError('Retired versioned HUD admission; use current extension evidence')
    if CONFIG.get('extension_stable_validation') or 'extension_stable_profile' in CONFIG:
        if CONFIG.get('extension_stable_profile') not in CURRENT_AUTHOR_PROFILES:
            raise ValueError('Select current-author-curated or current-author-retained for stable admission')
    if CONFIG.get('prospective_preserved_inputs') or CONFIG.get('extension_performance_validation'):
        raise ValueError('Retired prospective/performance admission; use current-author-curated inputs')
    if 'fresh_world_excluded_groups' in CONFIG:
        selected = CONFIG.get('fresh_world') or CONFIG.get('delivery_profile') == 'senluo-stable-lock-v1'
        if not selected or CONFIG.get('extension_stable_profile') != 'current-author-curated':
            raise ValueError('Addon group exclusions require an explicit current-author-curated selection')
    def location(key):
        value = Path(CONFIG[key]).expanduser()
        if not value.is_absolute():
            raise ValueError(f'{key} must be an absolute local path')
        return value.resolve()
    R, B, W, Q = (location(key) for key in ['output_dir', 'bds_root', 'world_dir', 'quality_dir'])
    if 'fresh_world' in CONFIG:
        fresh = CONFIG['fresh_world']
        if not isinstance(fresh, dict) or set(fresh) != {'level_name', 'seed', 'properties'}:
            raise ValueError('fresh_world requires level_name, seed and explicit generation properties')
        name = fresh['level_name']
        if not isinstance(name, str) or name in ['', '.', '..', W.name] or any(c in name for c in '/\\\r\n'):
            raise ValueError('fresh_world level_name must name a new world directory')
        if not isinstance(fresh['seed'], str) or not fresh['seed'] or any(c in fresh['seed'] for c in '\r\n'):
            raise ValueError('fresh_world seed must be explicit text')
        properties = fresh['properties']
        if not isinstance(properties, dict) or set(properties) != {'gamemode', 'difficulty', 'level-type'}:
            raise ValueError('fresh_world properties require gamemode, difficulty and level-type')
        if any(not isinstance(v, str) or not v or any(c in v for c in '\r\n') for v in properties.values()):
            raise ValueError('fresh_world generation properties must be single-line text')
        incompatible = ['identity_migration', 'container_recovery_plan', 'native_actor_recovery_plan',
                        'native_storage_reanchor_plan', 'prospective_preserved_inputs',
                        'preserved_additions', 'preserved_reconciliation', 'approved_runtime_retention',
                        'managed_drift_recovery', 'preserve_captured_experiments', 'startup_reconciliation',
                        'translation_reconciliation', 'extension_cache_validation',
                        'extension_performance_validation']
        if any(CONFIG.get(key) for key in incompatible):
            raise ValueError('fresh_world cannot reuse old-world recovery, retained inputs or QA overlays')
    LEASE, LOCK, AUTHORIZATION = (location(key) for key in ['lease_file', 'lock_file', 'authorization_file'])
    if not Path(CONFIG['python']).is_absolute():
        raise ValueError('python must be an absolute interpreter path')
    # Resolving a venv's python symlink would silently discard its site-packages.
    PY = Path(CONFIG['python']).absolute()
    if any(not Path(value).is_absolute() for value in CONFIG['sources'].values()):
        raise ValueError('Canonical source paths must be absolute')
    SOURCES = {key: Path(value).resolve() for key, value in CONFIG['sources'].items()}
    if set(SOURCES) != {'tavern', 'grilling', 'world-liquor'}:
        raise ValueError('The complete canonical family source set is required')
    T, C = SOURCES['tavern'], R / 'release-candidate'
    EXTENSION = Path(CONFIG['extension']).resolve() if CONFIG.get('extension') else None
    # An output or temporary engine may never be a parent/child of a live world
    # or a source checkout. Resolve symlinks before checking this boundary.
    protected_directories = [B, W, Q, *SOURCES.values(), *([EXTENSION] if EXTENSION else [])]
    if CONFIG.get('retention_root') is not None:
        retention_root = Path(CONFIG['retention_root'])
        if not retention_root.is_absolute() or retention_root == Path('/'):
            raise ValueError('retention_root must name an explicit absolute evidence directory')
        for protected in protected_directories:
            if retention_root.resolve() == protected or protected in retention_root.resolve().parents:
                raise ValueError('retention_root is inside protected data: ' + str(protected))
    for protected in protected_directories:
        if R == protected or R in protected.parents or protected in R.parents:
            raise ValueError(f'Output overlaps a protected path: {protected}')
    control_inputs = [CONFIG_PATH, AUTHORIZATION, PY.resolve(), ENTRY, Path(CONFIG['api_module']).resolve()]
    if LEASE == LOCK or LEASE.suffix != '.json' or LOCK.suffix != '.lock':
        raise ValueError('Use distinct .json maintenance lease and .lock files')
    for control in [LEASE, LOCK]:
        if control in control_inputs:
            raise ValueError('Maintenance control path is an existing input')
        for protected in [R, *protected_directories]:
            if control == protected or protected in control.parents or control in protected.parents:
                raise ValueError(f'Maintenance control overlaps protected data: {control}')
    SERVER = CONFIG['server_name']
    if not isinstance(SERVER, str) or not SERVER:
        raise ValueError('server_name is required')
    OWNER = 'Canonical family update ' + hashlib.sha256(str(R).encode()).hexdigest()[:12]
    NATIVE_PORT = int(CONFIG.get('native_port', 23900))
    SAVED_PORT = int(CONFIG.get('saved_port', 23910))
    if not (1024 <= NATIVE_PORT < 65535 and 1024 <= SAVED_PORT < 65535):
        raise ValueError('Isolated BDS ports must be within 1024..65534')
    if {NATIVE_PORT, NATIVE_PORT + 1} & {SAVED_PORT, SAVED_PORT + 1}:
        raise ValueError('The isolated engine ports overlap')
    STARTUP_MARKERS = CONFIG.get('startup_markers', [])
    if type(CONFIG.get('preserve_captured_experiments',False)) is not bool:
        raise ValueError('preserve_captured_experiments must be a boolean; flags cannot be supplied or invented')
    if not isinstance(STARTUP_MARKERS, list) or not STARTUP_MARKERS or any(not isinstance(marker, str) or not marker.strip() for marker in STARTUP_MARKERS):
        raise ValueError('startup_markers must be a nonempty list of nonempty strings')
    required_markers = ['Server started.', 'Registered kaleidoscope_world_liquor', '[Cookery board API 0.1.0] registered kaleidoscope_grilling:chopping_board/chicken_skin']
    if not all(marker in STARTUP_MARKERS for marker in required_markers):
        raise ValueError('Explicit server, World Liquor and Grilling family startup markers are required')
    if EXTENSION and '[MagicDatabase]' not in STARTUP_MARKERS:
        raise ValueError('The configured integration requires its initialization marker')
    sys.path.insert(0, str(T / 'tools'))
    if 'staging_repair' not in CONFIG:
        from stable_host_profiles import bind_source_catalog
        bind_source_catalog(EXTENSION)
    G = runpy.run_path(str(T / 'tools/family_guard.py'))
    _api_request = None


def hashes(path):
    return G['hashes'](Path(path))


def fresh_world_properties():
    fresh = CONFIG['fresh_world']
    return {**fresh['properties'], 'level-name': fresh['level_name'], 'level-seed': fresh['seed']}


def active_world():
    # world_dir remains the immutable old rollback source throughout the update.
    # Normal API lifecycle/readback follows the explicitly selected new name.
    if CONFIG.get('fresh_world'):
        properties = dict(line.split('=', 1) for line in (B / 'server.properties').read_text().splitlines()
                          if '=' in line and not line.lstrip().startswith('#'))
        if properties.get('level-name') == CONFIG['fresh_world']['level_name']:
            return B / 'worlds' / CONFIG['fresh_world']['level_name']
    return W


def atomic(path, value):
    return G['atomic'](Path(path), value)


def audit_candidate(path, receipt):
    from family_bundle import audit
    return audit(path, receipt)


def git(path, *args):
    return subprocess.check_output(['git', '-C', str(path), *args], text=True).strip()


def api(path, payload=None, method='GET'):
    global _api_request
    if _api_request is None:
        adapter = Path(CONFIG['api_module']).resolve()
        spec = importlib.util.spec_from_file_location('_local_bsm_api', adapter)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _api_request = module.req
    return _api_request(path, payload, method)


def summary():
    row = api('/api/server/' + quote(SERVER, safe='') + '/summary')
    return {key: row.get(key) for key in ['name', 'status', 'version', 'player_count']}


def lease_available():
    previous = read(LEASE) if LEASE.exists() else {}
    if previous and not (previous.get('state') in ['active', 'completed', 'failed'] and isinstance(previous.get('owner'), str) and isinstance(previous.get('candidate'), str)):
        raise ValueError('Maintenance lease has an unexpected schema; never overwrite another file')
    if previous.get('state') == 'active':
        raise RuntimeError('Another maintenance lease is active: ' + previous.get('owner', 'unknown'))
    return previous


def assert_lease():
    lease = read(LEASE)
    assert lease.get('state') == 'active' and lease.get('owner') == OWNER and lease.get('candidate') == str(R), 'Maintenance lease is not ours'


def command(args, log):
    with Path(log).open('w') as output:
        process = subprocess.run([str(arg) for arg in args], stdout=output, stderr=subprocess.STDOUT)
    if process.returncode:
        raise RuntimeError(f'Command failed ({process.returncode}); see {log}')


def validate_lifecycle_result(name, row):
    """Confirm a direct terminal result or an original completed task result."""
    assert name in ['stop', 'start'] and isinstance(row, dict), 'Invalid lifecycle result'
    allowed = {'stop': {'stopped', 'already_stopped'}, 'start': {'started', 'already_running'}}[name]
    assert row.get('status') == 'success', 'Lifecycle operation is not confirmed successful'
    if 'result' in row:
        assert not {'server_name', 'outcome'} & row.keys(), 'Ambiguous lifecycle result'
        result = row['result']
        assert isinstance(result, dict) and result.get('status') == 'success' and result.get('server_name') == SERVER, 'Completed lifecycle task belongs to another server or failed'
        assert 'outcome' not in result or result['outcome'] in allowed, 'Completed lifecycle task has an unexpected outcome'
    else:
        assert 'task_id' not in row and row.get('server_name') == SERVER and row.get('outcome') in allowed, 'Terminal lifecycle result belongs to another server or has an unexpected outcome'


def _lifecycle_readback(name):
    assert_lease()
    observed = summary()
    atomic(R / (name + '-readback.json'), observed)
    target = {'stop': 'STOPPED', 'start': 'RUNNING'}[name]
    assert observed.get('name') == SERVER and observed.get('status') == target, 'Lifecycle result is not confirmed by the current server summary'
    if name == 'stop':
        assert type(observed.get('player_count')) is int and observed['player_count'] == 0, 'Stopped server summary has unknown or nonzero players'
    verify_server_binding()


def action(name):
    """Issue one normal request; ambiguous responses never trigger another POST."""
    assert_lease()
    verify_server_binding()
    assert name in ['stop', 'start']
    answer = api('/api/server/' + quote(SERVER, safe='') + '/' + name, {}, 'POST')
    # Preserve the actual answer before interpreting its contract. BSM's direct
    # terminal route has already performed the operation when it returns.
    atomic(R / (name + '-response.json'), answer)
    assert isinstance(answer, dict), 'Lifecycle response is not an object'
    if 'task_id' not in answer:
        atomic(R / (name + '-result.json'), answer)
        assert 'result' not in answer, 'A direct lifecycle response cannot masquerade as a completed task'
        validate_lifecycle_result(name, answer)
        _lifecycle_readback(name)
        return
    assert set(answer) <= {'status', 'task_id', 'message'} and answer.get('status') == 'pending', 'Unknown or ambiguous lifecycle task response'
    task = answer['task_id']
    assert isinstance(task, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', task), 'Invalid lifecycle task identity'
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        row = api('/api/tasks/status/' + quote(task, safe=''))
        atomic(R / (name + '-task-response.json'), row)
        assert isinstance(row, dict) and row.get('status') in ['pending', 'running', 'success', 'error'], 'Unknown lifecycle task state'
        assert all(row[key] == task for key in ['id', 'task_id'] if key in row), 'Lifecycle task response belongs to another operation'
        if row['status'] in ['success', 'error']:
            atomic(R / (name + '-result.json'), row)
            validate_lifecycle_result(name, row)
            _lifecycle_readback(name)
            return
        time.sleep(.5)
    raise RuntimeError(name + ' timed out')


def require_merged_source(path, commit, remote_head):
    """A completed batch stays usable when later work reaches main."""
    git(path, 'fetch', '--no-tags', 'origin', 'main')
    merged = subprocess.run(['git', '-C', str(path), 'merge-base', '--is-ancestor', commit, remote_head], capture_output=True)
    assert merged.returncode == 0, 'Selected source is not merged into its remote main'


def source_state(verify_remote=False):
    result = {}
    from family_update.source_holds import selected,verify_source,selected_extension,verify_extension_source
    lock=read(T/'family/upstream.lock.json');requested=CONFIG.get('held_sources',[])
    assert set(lock.get('deployment_holds',{}))==set(requested),'Active completion holds must be retained explicitly before any live update'
    holds=selected(lock,requested)
    extension_hold=selected_extension(lock,CONFIG.get('extension_hold',False))
    if extension_hold:
        assert EXTENSION,'Private hold needs its canonical retained source'
        holds['extension']=extension_hold
    paths = {**SOURCES, **({'extension': EXTENSION} if EXTENSION else {})}
    for name, path in paths.items():
        config = read(path / 'baseline.json')
        commit = git(path, 'rev-parse', 'HEAD')
        assert not git(path, 'status', '--porcelain'), f'Canonical {name} must be clean'
        if name in holds:
            hold=holds[name];reason_root=Path(hold.get('_private_metadata_root',T));reason=reason_root/hold['reason_file']
            assert git(reason_root,'show','HEAD:'+hold['reason_file'])==reason.read_text().strip(),'Hold reason must be committed and unchanged'
            assert commit==hold['commit'] and config['version']==hold['version'] and config['source_trees']==hold['source_trees'],'Held revision differs from canonical declaration'
        row = {'path': str(path), 'commit': commit, 'tree': git(path, 'rev-parse', 'HEAD^{tree}'), 'repository': config['repository'], 'version': config['version'], 'baseline_sha256': sha(path / 'baseline.json'), 'source_trees': config['source_trees']}
        if verify_remote:
            # CI evidence resolves the pinned PR's head tree, which may not be
            # reachable from main after a squash merge.
            numbers = [CONFIG.get('pull_requests', {}).get(name),
                       CONFIG.get('runtime_ci_pull_requests', {}).get(name)]
            for number in sorted({number for number in numbers if number}):
                git(path, 'fetch', '--quiet', '--no-tags', 'origin', f'refs/pull/{int(number)}/head')
            if name == 'extension':
                from family_update.repository_identity import current_name, verify_remote as verify_repository
                target=read(path/'.repo-target.json')
                assert target.get('private') is True and target.get('logical_runtime_repository')==config['repository'], 'Private extension remote identity must be reviewed'
                assert target['repository'] == current_name('casama233/senluo-family-integration-private')
                expected='https://github.com/'+target['repository']
                assert git(path,'remote','get-url','origin').removesuffix('.git')==expected, 'Private extension remote differs'
                from family_update.github_reads import api_json
                profile=api_json('repos/'+target['repository'])
                expected_target=verify_repository(profile,target['repository'])
                assert all(target[k]==expected_target[k] for k in ['repository','repository_id','private','owner']), 'Private target metadata differs from reviewed transfer'
                row['remote_repository']=target['repository']
            else:
                from family_update.repository_identity import current_name, verify_remote as verify_repository
                from family_update.github_reads import api_json
                target=read(path/'.repo-target.json')
                expected_target=verify_repository(api_json('repos/'+current_name(config['repository'])),config['repository'])
                assert target.get('logical_runtime_repository')==config['repository']
                assert all(target[k]==expected_target[k] for k in ['repository','repository_id','private','owner']), 'Public target metadata differs from reviewed transfer'
                assert git(path,'remote','get-url','origin').removesuffix('.git')=='https://github.com/'+expected_target['repository'], 'Public canonical remote differs'
                row['remote_repository']=expected_target['repository']
            remote_head = git(path, 'ls-remote', 'origin', 'refs/heads/main').split()[0]
            if name=='extension' and extension_hold:
                verify_extension_source(path,extension_hold,remote_head,git)
                row['held_revision']=extension_hold
            elif name in holds:
                assert verify_source(path,config,holds[name],git)==remote_head
                row['held_revision']=holds[name]
            else:require_merged_source(path, commit, remote_head)
            row['remote_main'] = remote_head
        result[name] = row
    return result


def live_inventory():
    return pack_inventory(active_world(), B, hash_files=hashes)


def pack_inventory(world, bds, *, include_manifest=False, hash_files=None):
    if hash_files is None:
        from family_guard import hashes as hash_files
    rows, refs = [], {}
    for side in ['behavior', 'resource']:
        refs[side] = read(world / ('world_' + side + '_packs.json'))
        roots = {}
        # World references can resolve to BDS-global packs. Resolve the complete
        # identity once; a world/global collision is ambiguous, never priority.
        searched = set()
        for directory in [world / (side + '_packs'), bds / (side + '_packs')]:
            if directory.resolve() in searched or not directory.is_dir():
                continue
            searched.add(directory.resolve())
            for root in directory.iterdir():
                if (root / 'manifest.json').is_file():
                    uid = read(root / 'manifest.json')['header']['uuid']
                    roots.setdefault(uid, []).append(root)
        for ref in refs[side]:
            matches = roots.get(ref['pack_id'], [])
            assert len(matches) == 1, ('Missing or ambiguous live UUID', ref)
            path = matches[0]
            files = hash_files(path)
            row = {'uuid': ref['pack_id'], 'side': side, 'version': ref['version'],
                   'path': str(path), 'files': files}
            if include_manifest:
                manifest_bytes = (path / 'manifest.json').read_bytes()
                manifest = json.loads(manifest_bytes.decode('utf-8-sig'))
                assert manifest['header']['uuid'] == ref['pack_id'], 'Installed UUID changed during inventory: ' + ref['pack_id']
                files['manifest.json'] = hashlib.sha256(manifest_bytes).hexdigest()
                row.update(version=manifest['header']['version'], modules=manifest['modules'],
                           dependencies=manifest.get('dependencies', []))
            rows.append(row)
    return {'packs': rows, 'refs': refs}


def check_live_against_policy(inventory):
    policy = read(Q / 'senluo-policy.json')
    if CONFIG.get('live_selected_repair'):
        from family_update.selected_repair import inputs
        inputs(inventory, policy)
        return policy
    if CONFIG.get('fresh_world') and active_world() == W:
        # Observed old bytes are backed up, never admitted or selected as inputs.
        return policy
    receipt = read(policy['approved_receipt'])
    expected = {pack['uuid']: pack for pack in receipt['packs']}
    if CONFIG.get('managed_drift_recovery'):
        from family_update.managed_drift_recovery import matches_receipt, check_observed
        if matches_receipt(inventory, receipt):
            assert G['audit'](active_world(), policy)['ok'], 'Approved inventory failed family audit'
        else:
            check_observed(inventory)
        return policy
    from family_update.preserved_additions import review
    expected,order=review(inventory,expected,receipt['order'],policy['managed_uuids'])
    assert set(inventory['refs']) == set(order) and all([ref['pack_id'] for ref in inventory['refs'][side]] == uids for side, uids in order.items()), 'Unreviewed pack order change'
    actual = {pack['uuid']: pack for pack in inventory['packs']}
    assert all(pack['side'] == expected[pack['uuid']]['side'] for pack in inventory['packs']), 'Unreviewed pack side change'
    assert all(ref['version'] == actual[ref['pack_id']]['version'] for refs in inventory['refs'].values() for ref in refs), 'Pack reference version differs from inventory'
    from family_update.current_author_validation import curated_live_inputs_match
    if curated_live_inputs_match(inventory, expected):
        return policy
    assert G['audit'](active_world(), policy)['ok'], 'Approved inventory failed family audit'
    for pack in inventory['packs']:
        row = expected[pack['uuid']]
        assert pack['files'] == row['files'] and pack['version'] == row['version'], 'Investigate full-stack drift: ' + pack['uuid']
    return policy


def external_input_hashes():
    result={key: sha(Path(CONFIG[key])) for key in ['identity_migration', 'container_recovery_plan','native_actor_recovery_plan','extension_validation','extension_stable_validation','extension_stable_local_artifact','preserved_additions','approved_runtime_retention','native_storage_reanchor_plan'] if CONFIG.get(key)}
    if CONFIG.get('extension_hold_source'):
        path=Path(CONFIG['extension_hold_source'])
        if path.exists():result['extension_hold_source']=sha(path)
        else:
            from family_update.source_holds import selected_extension,private_extension_hold
            lock=read(T/'family/upstream.lock.json')
            assert EXTENSION, 'Missing hold needs its configured canonical private source'
            assert path==EXTENSION/'maintenance/deployment-hold.json', 'Missing hold path must belong to configured canonical private source'
            commit=git(EXTENSION,'rev-parse','HEAD')
            assert private_extension_hold(path) is None
            assert selected_extension(lock,CONFIG.get('extension_hold',False)) is None
            assert not path.exists() and git(EXTENSION,'rev-parse','HEAD')==commit and not git(EXTENSION,'status','--porcelain'), 'Private hold authority changed during capture'
            result['extension_hold_source']={'state':'canonical_absent','path':str(path),'source_commit':commit,'source_tree_oid':git(EXTENSION,'rev-parse',commit+'^{tree}')}
    if CONFIG.get('preserved_additions'):
        for uid,row in read(Path(CONFIG['preserved_additions']))['packs'].items():
            result['preserved_archive:'+uid]=sha(row['artifact']['path'])
    from family_update.current_author_validation import curated_inputs_enabled,input_refs as curated_inputs
    if curated_inputs_enabled():
        result.update(curated_inputs())
    else:
        from family_update.managed_drift_recovery import input_refs as managed_drift_inputs
        result.update(managed_drift_inputs())
    from family_update.fishing_native_observer import input_refs as fishing_observer_inputs
    result.update(fishing_observer_inputs())
    if CONFIG.get('preinstall_recovery_output'):
        from family_update.preinstall_recovery import input_refs as preinstall_inputs
        result.update(preinstall_inputs())
    if CONFIG.get('live_selected_repair'):
        from family_update.selected_repair import review
        _, binding = review()
        result['live_selected_repair'] = binding['sha256']
    from family_update.normal_idle_update import input_refs as normal_idle_inputs
    result.update(normal_idle_inputs())
    return result


def verify_predeploy():
    original = read(R / 'production-before/inventory.json')
    assert live_inventory() == original, 'Concurrent live pack/order changes; use a new output directory'
    for filename in ['senluo-policy.json', 'family_guard.py', 'policy.py', 'vibrant_audit.py']:
        assert sha(Q / filename) == sha(R / 'production-before' / filename), 'Concurrent policy/tool change: ' + filename
    assert sha(Q.parent / 'addon_localizations/index.json') == sha(R / 'production-before/index.json'), 'Concurrent localization index change'
    assert sha(B / 'server.properties') == sha(R / 'production-before/server.properties'), 'Concurrent server configuration change'
    assert sha(B / 'bedrock_server') == read(R / 'production-before/capture.json')['engine_sha256'], 'BDS changed since capture'
    return original


def orchestration_hashes():
    paths = [ENTRY, *sorted(MODULES.glob('*.py'))]
    return {str(path.relative_to(ENTRY.parent)): sha(path) for path in paths if not path.name.startswith('test_')}


def verify_merged_runner():
    from family_update.repository_identity import current_name, verify_remote as verify_repository
    from family_update.github_reads import api_json

    target = read(T / '.repo-target.json')
    repository = read(T / 'baseline.json')['repository']
    expected = verify_repository(api_json('repos/' + current_name(repository)), repository)
    assert all(target[key] == expected[key] for key in ['repository', 'repository_id', 'private', 'owner']), 'Runner repository identity changed'
    assert git(T, 'remote', 'get-url', 'origin').removesuffix('.git') == 'https://github.com/' + expected['repository'], 'Runner remote differs'
    git(T, 'fetch', '--no-tags', 'origin', 'main')
    remote_head = git(T, 'rev-parse', 'refs/remotes/origin/main')
    for relative, digest in orchestration_hashes().items():
        assert sha(T / 'tools' / relative) == digest, 'Running tool differs from canonical: ' + relative
        raw = subprocess.check_output(['git', '-C', str(T), 'show', remote_head + ':tools/' + relative])
        assert hashlib.sha256(raw).hexdigest() == digest, 'Runner is not the reviewed merged tool: ' + relative
    assert Path(sys.executable).absolute() == PY, f'Run the command with the configured interpreter: {PY}'


def verify_canonical_runner(*, lease_bound=False):
    # A reviewable worktree can plan, but only committed canonical tool bytes
    # may execute a release. Copying the CLI elsewhere does not bypass this.
    if 'staging_repair' in CONFIG:
        # The runner must be merged. The reviewed staging candidate retains its
        # own local source provenance and validates its target in staging_repair.
        verify_merged_runner()
        return
    if lease_bound:
        # The transaction already admitted these merged sources before stopping
        # live. A later remote merge must not roll back a healthy installation.
        # Only our active lease may use the exact captured source/tool/config.
        assert_lease()
        evidence = read(R / 'build-evidence.json')
        assert sha(CONFIG_PATH) == evidence['config_sha256'], 'Transaction configuration changed'
        assert orchestration_hashes() == evidence['orchestration_sha256'], 'Transaction runner changed'
        current = source_state()
        assert set(current) == set(evidence['sources']), 'Transaction source set changed'
        for name, row in current.items():
            assert all(evidence['sources'][name].get(key) == value for key, value in row.items()), 'Transaction source changed: ' + name
    else:
        source_state(verify_remote=True)
    for relative, digest in orchestration_hashes().items():
        assert sha(T / 'tools' / relative) == digest, 'Running update tool differs from canonical: ' + relative
    assert Path(sys.executable).absolute() == PY, f'Run the command with the configured interpreter: {PY}'
    subprocess.run([str(PY), '-c', 'import nbtlib, leveldb'], check=True, capture_output=True)
    verify_server_binding()


def select_approved_runtime_retention(original, states):
    from family_update.approved_runtime_retention import select
    from family_update.workflow import validate_admitted_ci_rows
    return select(CONFIG.get('approved_runtime_retention'), read(T/'family/upstream.lock.json'), SOURCES.copy(), states,
                  original, R/'production-before/senluo-policy.json', validate_admitted_ci_rows, output_root=R)


def verify_candidate_sources():
    assert not any((R / name).exists() for name in ('retired-copies.json', 'reviewed-retirement.json')), 'Retired output cannot resume or redeploy; use a new candidate'
    evidence = read(R / 'build-evidence.json')
    assert sha(CONFIG_PATH) == evidence['config_sha256'], 'Update configuration changed; use a new output directory'
    assert orchestration_hashes() == evidence['orchestration_sha256'], 'Update runner changed; rebuild with reviewed tools'
    assert external_input_hashes()==evidence.get('external_input_sha256',{}), 'Recovery/reconciliation input changed after build'
    current = source_state(verify_remote=True) if CONFIG.get('approved_runtime_retention') else source_state()
    assert set(current) == set(evidence['sources']), 'Canonical source set changed'
    for name, row in evidence['sources'].items():
        assert all(current[name][key] == row[key] for key in current[name]), 'Canonical source changed since candidate build: ' + name
    assert sha(T / 'family/upstream.lock.json') == evidence['upstream_lock_sha256'], 'Family lock changed'
    for name, digest in evidence['tool_sha256'].items():
        assert sha(T / 'tools' / name) == digest, 'Canonical tool changed: ' + name
    assert sha(C / 'family-receipt.json') == evidence['candidate_receipt_sha256'], 'Assembled receipt changed'
    receipt = read(C / 'family-receipt.json')
    if CONFIG.get('live_selected_repair'):
        from family_update.selected_repair import verify_candidate
        verify_candidate(receipt, read(R / 'production-before/inventory.json'),
                         read(R / 'production-before/senluo-policy.json'))
    if CONFIG.get('managed_drift_recovery'):
        from family_update.managed_drift_recovery import verify_owner_accepted_inputs
        verify_owner_accepted_inputs(receipt, read(R / 'production-before/inventory.json'))
    from family_update.current_author_validation import curated_inputs_enabled,verify_curated_inputs,verify_replacement_inputs
    replacement_selection=None
    if evidence.get('author_replacement_selection'):
        path=R/'author-replacement-selection.json'
        assert evidence['author_replacement_selection']==report_ref(path), 'Replacement input selection changed after assembly'
        replacement_selection=read(path)
    if curated_inputs_enabled():
        path=R/'curated-input-selection.json'
        assert evidence.get('curated_input_selection')==report_ref(path), 'Curated input selection changed after assembly'
        verify_curated_inputs(receipt,read(path),replacement_selection,prior_uuids={pack['uuid'] for pack in read(R/'production-before/inventory.json')['packs']})
    else:
        assert not evidence.get('curated_input_selection'), 'Curated input selection requires its fresh profile'
        if replacement_selection is not None:verify_replacement_inputs(receipt,replacement_selection,prior_uuids={pack['uuid'] for pack in read(R/'production-before/inventory.json')['packs']})
    if CONFIG.get('approved_runtime_retention'):
        original = read(R/'production-before/inventory.json')
        _, _, retention = select_approved_runtime_retention(original, current)
        assert retention == evidence.get('approved_runtime_retention'), 'Approved runtime selection changed after build'
        from family_update.approved_runtime_retention import verify_candidate
        verify_candidate(receipt, original, retention)
    else:
        assert not evidence.get('approved_runtime_retention'), 'Retained build needs its explicit configuration'
    audit_candidate(C, receipt)
    return receipt


def quality(candidate, receipt):
    tool = runpy.run_path(str(Q / 'vibrant_audit.py'))
    rows = [tool['manifest_file'](candidate / (pack['side'] + '_packs') / pack['uuid'] / 'manifest.json') for pack in receipt['packs']]
    report = tool['audit'](rows, require_all_pbr=True, complete=True)
    assert report['ok'], report
    return report


def versions(receipt):
    return {pack['source'].get('repository'): pack['version'] for pack in receipt['packs'] if pack['side'] == 'behavior' and pack['source']['owner'] == 'owned'}


def report_ref(path):
    return {'path': str(path), 'sha256': sha(path)}


def archive_paths():
    result = []
    for value in CONFIG['archives']:
        path = Path(value).resolve()
        result.extend(sorted(path.rglob('*.mcaddon')) if path.is_dir() else [path])
    return list(dict.fromkeys(result))


def engine_inputs(world_receipt=None):
    """Pin everything used by the isolated engine, including builtin packs."""
    roots = ['definitions', 'behavior_packs', 'resource_packs', 'config', 'minecraftpe', 'treatments']
    # Newer BDS builds load profiler/bootstrap inputs from the genuine data tree.
    # Older distributions without data retain their actual input inventory.
    if (B / 'data').exists():
        assert (B / 'data').is_dir(), 'BDS data input must be a directory'
        roots.append('data')
    trees={name:hashes(B/name) for name in roots}
    # Normal BDS shutdown deletes client delivery ZIPs. They are excluded only
    # after verifying every byte against the active resource pack, and are not
    # copied into isolated engines. Unknown files remain pinned inputs.
    for name in client_pack_cache():trees['minecraftpe'].pop(name)
    result = {'binary': sha(B / 'bedrock_server'), 'trees': trees}
    if world_receipt is not None:
        from family_update.engine_pack_projection import project
        projection = project(trees, world_receipt)
        if projection is not None:
            result['global_pack_projection'] = projection
    return result


def client_pack_cache():
    import re,zipfile
    paths=list((B/'minecraftpe').glob('*.zip'))
    if not paths:return {}
    refs={r['pack_id']:r['version'] for r in read(W/'world_resource_packs.json')}
    roots={}
    for path in (W/'resource_packs').glob('*/manifest.json'):
        uid=read(path)['header']['uuid']
        if uid in refs:
            assert uid not in roots, 'Ambiguous resource UUID in cache validation'
            roots[uid]=path.parent
    verified={}
    for path in paths:
        match=re.fullmatch(r'([0-9a-f-]{36})_(\d+)\.(\d+)\.(\d+)\.zip',path.name)
        if not match:continue
        uid=match[1];version=list(map(int,match.groups()[1:]))
        if uid not in refs or version!=refs[uid]:continue
        expected=hashes(roots[uid])
        with zipfile.ZipFile(path) as archive:
            names=archive.namelist();assert len(names)==len(set(names)), 'Duplicate client cache entries'
            actual={n:hashlib.sha256(archive.read(n)).hexdigest() for n in names if not n.endswith('/')}
        assert actual==expected, 'Client resource cache differs from active pack: '+path.name
        verified[path.name]={'uuid':uid,'version':version,'sha256':sha(path),'files':len(actual),'exact_active_resource_bytes':True}
    return verified


def verify_server_binding():
    """Bind the API server to exactly the files the command will manipulate."""
    settings = api('/api/settings/get')
    api_root = Path(settings['settings']['paths']['servers'])
    assert api_root.is_absolute(), 'BSM servers path must be absolute'
    mappings = sorted(CONFIG.get('api_path_mappings', []), key=lambda row: len(Path(row['api_prefix']).parts), reverse=True)
    local_root = api_root
    for mapping in mappings:
        prefix = Path(mapping['api_prefix'])
        destination = Path(mapping['local_prefix'])
        assert prefix.is_absolute() and destination.is_absolute()
        if api_root == prefix or prefix in api_root.parents:
            local_root = destination / api_root.relative_to(prefix)
            break
    assert (local_root / SERVER).resolve() == B, 'Configured BDS root is not the API server directory'
    response = api('/api/server/' + quote(SERVER, safe='') + '/properties/get')
    level_name = response['properties']['level-name']
    assert isinstance(level_name, str) and level_name not in ['', '.', '..'] and '/' not in level_name and '\\' not in level_name, 'Unexpected active world name'
    world = active_world()
    assert (B / 'worlds' / level_name).resolve() == world, 'Configured world is not the active API world'
    assert response['raw_content'].encode() == (B / 'server.properties').read_bytes(), 'API and local server.properties differ'
    assert summary()['name'] == SERVER, 'API summary identifies a different server'
    return {'server': SERVER, 'bds_root': str(B), 'world_dir': str(world), 'api_servers_path': str(api_root), 'level_name': level_name, 'properties_sha256': sha(B / 'server.properties')}
