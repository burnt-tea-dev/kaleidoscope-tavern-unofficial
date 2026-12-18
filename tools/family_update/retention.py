"""Retire generated copies while the current maintenance roots protect recovery points."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import time
from .storage import assert_idle, mount_names, mount_table
from family_guard import world_acceptance

MARKER = 'retired-copies.json'
COPIES = (
    'release-candidate/behavior_packs', 'release-candidate/resource_packs',
    'exact-engine/worlds/Family QA/db',
    'exact-engine/worlds/Family QA/behavior_packs',
    'exact-engine/worlds/Family QA/resource_packs',
    'saved-world-engine/worlds/Saved World QA/db',
    'saved-world-engine/worlds/Saved World QA/behavior_packs',
    'saved-world-engine/worlds/Saved World QA/resource_packs',
)
BACKUPS = ('production-snapshot', 'production-rollback', 'production-staged')
FAILED_PACK_COPIES = ('failed-behavior_packs', 'failed-resource_packs')
SKIP = {'.git', 'release-candidate', 'exact-engine', 'saved-world-engine',
        'production-snapshot', 'production-rollback', 'production-staged',
        'production-original-db', 'node_modules', 'venv', '__pycache__',
        'db', 'behavior_packs', 'resource_packs', *FAILED_PACK_COPIES}
EXPLICIT_MARKER = 'reviewed-retirement.json'
ENGINE_INPUTS = ('exact-engine/bedrock_server', 'saved-world-engine/bedrock_server')
REPORTS = ('deployment-result.json', 'poststart-verification.json',
           'saved-world-report.json', 'exact-engine/native-report.json',
           'production-before/backup-receipt.json', 'admission-report.json',
           'reviewed-family-receipt.json', 'build-evidence.json',
           'static-evidence.json', 'rollback-map.json',
           'production-before/inventory.json')
M1_RECEIPT = 'receipt.json'
RUN_INTERMEDIATES = {'release-candidate', 'batch-inputs', 'pair'}
INTERMEDIATE_AGE_NS = 72 * 60 * 60 * 1_000_000_000


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _absolute(value):
    p = Path(value)
    if not p.is_absolute() or '..' in p.parts:
        raise ValueError('Retention paths must be explicit absolute paths: ' + str(p))
    return p


def _overlap(a, b):
    return a == b or a in b.parents or b in a.parents


def _mount_paths():
    return {point for _, _, point in mount_table()}


def _safe_path(p, root, mounts, allow_mount=False):
    if p != root and root not in p.parents:
        raise ValueError('Outside configured retention root: ' + str(p))
    if '.git' in p.parts:
        raise ValueError('Git/source paths cannot be retired: ' + str(p))
    for parent in (p, *p.parents):
        if parent.is_symlink():
            raise ValueError('Symlink retention path: ' + str(parent))
        # The configured root may itself be a mount point. Anything mounted
        # below it belongs to another owner and is never a deletion target.
        if not allow_mount and parent in mounts and root in parent.parents:
            raise ValueError('Mounted retention ancestor: ' + str(parent))
    if not allow_mount and p != root and (p in mounts or any(p in mount.parents for mount in mounts)):
        raise ValueError('Mounted retention path: ' + str(p))


def _read(p, root, mounts, allow_mount=False):
    _safe_path(p, root, mounts, allow_mount=allow_mount)
    info = p.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('Metadata must be a regular file: ' + str(p))
    return json.loads(p.read_text(encoding='utf-8-sig'))


def _stat(p):
    s = p.lstat()
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns]


def _walk(p, root, mounts, identities=False):
    """One metadata pass, reject mounts/symlinks/special entries; never read bytes."""
    _safe_path(p, root, mounts)
    if not p.exists():
        return {'present': False, 'files': set(), 'allocated_bytes': 0}
    if not p.is_dir():
        raise ValueError('Copy target must be a directory: ' + str(p))
    names, seen, total = set(), set(), 0
    metadata = {}
    if identities:
        info = p.lstat()
        metadata = {'file_metadata': {}, 'file_allocated_bytes': {},
                    'directory_metadata': {'.': [info.st_dev, info.st_ino, info.st_mode]}}
    for directory, dirs, files in os.walk(p, followlinks=False):
        for name in [*dirs, *files]:
            child = Path(directory) / name
            if name == '.git' or child in mounts:
                raise ValueError('Mounted/Git entry cannot be removed: ' + str(child))
            s = child.lstat()
            if not (stat.S_ISREG(s.st_mode) or stat.S_ISDIR(s.st_mode)):
                raise ValueError('Symlink/non-regular copy entry: ' + str(child))
            if stat.S_ISREG(s.st_mode):
                relative = child.relative_to(p).as_posix()
                names.add(relative)
                if identities:
                    metadata['file_metadata'][relative] = [s.st_dev, s.st_ino, s.st_size,
                                                          s.st_mtime_ns, s.st_ctime_ns, s.st_nlink]
                    metadata['file_allocated_bytes'][relative] = s.st_blocks * 512
            elif identities:
                metadata['directory_metadata'][child.relative_to(p).as_posix()] = [s.st_dev, s.st_ino, s.st_mode]
            key = s.st_dev, s.st_ino
            if key not in seen:
                total += s.st_blocks * 512
                seen.add(key)
    return {'present': True, 'files': names, 'allocated_bytes': total, **metadata}


def _paths(value):
    if isinstance(value, (str, Path)):
        if str(value).startswith('/'):
            yield _absolute(value)
    elif isinstance(value, dict):
        for child in value.values():
            yield from _paths(child)
    elif isinstance(value, (list, tuple, set)):
        for child in value:
            yield from _paths(child)


def _context(protected, lease, references):
    guards = set(_paths(protected)) | set(_paths(references))
    state = {}
    if lease is not None:
        if isinstance(lease, dict):
            state = lease
        else:
            path = _absolute(lease)
            guards.add(path)
            state = json.loads(path.read_text()) if path.exists() else {}
        guards.update(_paths(state))
    table = mount_table()
    return sorted({name for guard in guards for name in mount_names(guard, table)}), state


def _date(value):
    date = datetime.datetime.fromisoformat(value)
    if date.tzinfo is None:
        raise ValueError('Deployment time must include a timezone')
    return date


def _require(value, message):
    if not value:
        raise ValueError(message)


def _runs(report, saved=False):
    rows = report.get('runs', [])
    _require([r.get('phase') for r in rows] == ['first', 'restart'], 'Both native phases are required')
    for row in rows:
        _require(row.get('ok') is True and row.get('started') is True and
                 row.get('family_initialized') is True and row.get('errors') == [] and
                 row.get('exit_code') == 0 and row.get('real_player_connections') == 0,
                 'Native phase did not complete successfully')
        if saved:
            _require(row.get('player_records_unchanged') is True and
                     row.get('custom_container_inventories_retained') is True,
                     'Saved-world preservation did not pass')


def _proof(r, root, mounts):
    saved = _read(r / 'saved-world-report.json', root, mounts)
    fresh = saved.get('native_acceptance_source') == 'fresh_world'
    saved_native = fresh or saved.get('native_acceptance_source') == 'saved_world'
    native_report = 'saved-world-report.json' if saved_native else 'exact-engine/native-report.json'
    # Only the explicit new contract reuses the stopped-world rehearsal as BDS
    # evidence. A missing historical fresh-world report remains incomplete.
    report_names = tuple(name for name in REPORTS
                         if not saved_native or name != 'exact-engine/native-report.json')
    docs = {name: saved if name == 'saved-world-report.json' else _read(r / name, root, mounts)
            for name in report_names}
    dep, post = docs['deployment-result.json'], docs['poststart-verification.json']
    native = docs[native_report]
    backup, admission = docs['production-before/backup-receipt.json'], docs['admission-report.json']
    reviewed, build = docs['reviewed-family-receipt.json'], docs['build-evidence.json']
    static_evidence, rollback = docs['static-evidence.json'], docs['rollback-map.json']
    _require(dep.get('state') == 'deployed_running', 'Deployment is not deployed_running')
    _date(dep['completed_at'])
    _require(dep.get('guard_admission_passed') is True and admission.get('ok') is True, 'Original guard admission did not pass')
    digest, assembled = dep.get('receipt_sha256'), dep.get('assembled_receipt_sha256')
    _require(isinstance(digest, str) and bool(digest) and isinstance(assembled, str) and bool(assembled), 'Missing existing receipt identities')
    _require(digest == post.get('receipt_sha256') == admission.get('reviewed_receipt_sha256'), 'Reviewed receipt binding differs')
    _require(all(row.get('candidate_receipt_sha256') == assembled for row in [saved, native, admission, build, static_evidence]), 'Assembled receipt binding differs')
    _require(reviewed.get('assembled_receipt') == {'path': str(r / 'release-candidate/family-receipt.json'), 'sha256': assembled}, 'Reviewed assembled receipt path differs')
    _require(dep.get('poststart_report') == str(r / 'poststart-verification.json'), 'Poststart report path differs')
    _require(dep.get('rollback') == str(r / 'production-rollback') and rollback.get('backup') == str(r / 'production-snapshot'), 'Rollback paths differ')
    _require(rollback.get('original_inventory') == str(r / 'production-before/inventory.json') and not rollback.get('incomplete_rollback'), 'Rollback inventory binding differs')
    _require(post.get('ok') is True and post.get('summary', {}).get('status') == 'RUNNING' and
             post.get('exact_pack_files_and_order') is True and post.get('whole_stack_quality') is True and
             post.get('native_started') is True and post.get('family_initialized') is True and
             post.get('errors') == [] and post.get('drift', {}).get('ok') is True, 'Poststart verification did not pass')
    _require(reviewed.get('acceptance', {}).get('static') is True and reviewed['acceptance'].get('bds') is True and
             world_acceptance(reviewed) and static_evidence.get('ok') is True and
             static_evidence.get('pr_checks_verified') is True, 'Complete family gates did not pass')
    _require(native.get('bds') is True and native.get('exact_files_checked') is True and
             native.get('test_only_overlays') == [] and native.get('simulated_players') is False and
             native.get('players' if saved_native else 'real_players') == 0,
             'Exact native evidence did not pass')
    world_keys = ['fresh_world_initialization', 'world_persistence', 'bds'] if fresh else ['fresh_stopped_backup', 'existing_world_loaded', 'saved_world_migration', 'bds']
    _require(all(saved.get(key) is True for key in world_keys) and
             saved.get('test_only_overlays') == [] and saved.get('simulated_players') is False and saved.get('players') == 0,
             'Fresh stopped saved-world evidence did not pass')
    _require((fresh or saved.get('player_records_before') == saved.get('player_records_after')) and
             saved.get('engine_sha256') == native.get('engine_sha256') and bool(saved.get('engine_sha256')) and
             saved.get('engine_inputs') == native.get('engine_inputs') and bool(saved.get('engine_inputs')), 'Saved/native engine or player binding differs')
    if not saved_native:
        _runs(native)
    _runs(saved, saved=not fresh)
    if fresh:
        first, restart = saved['runs']
        _require(saved.get('saved_world_migration') is False and saved.get('existing_world_loaded') is False and
                 reviewed.get('world_initialization', {}).get('kind') == 'fresh_world', 'Fresh initialization was mislabeled as migration')
        _require(not any(name == 'level.dat' or name.startswith('db/') for name in first['world_input_files']) and
                 restart['world_input_files'] == first['world_output_files'] and
                 saved['world_files'] == restart['world_output_files'], 'Fresh first/restart database binding differs')
        _require(all(row.get('generated_database') is True and row.get('commands_sent') is False for row in saved['runs']), 'Fresh world contains unverified generation or probe commands')
        _require(dep.get('fresh_world') == post.get('active_world_binding', {}).get('world_dir') and
                 Path(dep['fresh_world']).name == reviewed['world_initialization']['level_name'], 'Delivered fresh world binding differs')
    _require(backup.get('status') == 'consistent_stopped_backup' and backup.get('live_status') == 'STOPPED' and
             backup.get('consistent_stopped_snapshot') == str(r / 'production-snapshot') and
             saved.get('rollback_snapshot' if fresh else 'snapshot_source') == str(r / 'production-snapshot') and
             saved.get('snapshot_cutoff') == backup.get('recorded_at') and bool(backup.get('files')) and
             backup.get('files', {}).get('level.dat') == backup.get('level_dat_sha256'), 'Stopped backup binding differs')
    refs = {ref['path']: ref for ref in reviewed.get('evidence', {}).get('reports', [])}
    for name in dict.fromkeys(['saved-world-report.json', native_report, 'production-before/backup-receipt.json', 'build-evidence.json', 'static-evidence.json']):
        _require(str(r / name) in refs and bool(refs[str(r / name)].get('sha256')), 'Missing reviewed report reference: ' + name)
    _require(saved.get('backup_receipt') == refs[str(r / 'production-before/backup-receipt.json')], 'Saved-world backup receipt reference differs')
    _require(dep.get('versions') == post.get('versions') == native.get('versions') == build.get('versions'), 'Version metadata differs')
    _require(post.get('pack_count') == len(reviewed.get('packs', [])) == admission.get('complete_packs') and
             len(reviewed.get('packs', [])) > 0, 'Complete pack count differs')
    # Explicit source inputs inside the deletable copies are never valid ownership.
    source_paths = list(_paths(build.get('sources', {})))
    for p in source_paths:
        _require(not any(_overlap(p, r / rel) for rel in COPIES + BACKUPS), 'Recorded source overlaps a copy target')
    managed = _managed_rollback(docs, r, root, mounts)
    identity = {'output': str(r), 'completed_at': dep['completed_at'], 'reviewed_receipt_sha256': digest,
                'assembled_receipt_sha256': assembled, 'backup_receipt': saved['backup_receipt'],
                'report_metadata': {name: _stat(r / name) for name in report_names}}
    if managed:
        identity['managed_report_metadata'] = managed
    return {'identity': identity, 'docs': docs}


def _is_m1_output(path):
    return all((path / name).is_file() for name in
               (M1_RECEIPT, 'candidate-lock.json', 'previous-lock.json'))


def _managed_rollback(docs, r, root, mounts):
    """Bind the additional retained copies to the original accepted sources.

    Never consult LIVE or reclassify the observed drift as an approved backup.
    These inputs already belong to the reviewed deployment's evidence chain.
    """
    from .managed_drift_recovery import projection, receipt_inventory, inventory_sha256, files_sha256
    refs = docs['reviewed-family-receipt.json'].get('evidence', {}).get('reports', [])
    record_path = r / 'trusted-pack-rollback.json'
    if not any((r / name).exists() or (r / name).is_symlink() for name in ('trusted-pack-rollback.json', 'trusted-pack-rollback', 'observed-global-displaced')) and not any(row.get('path') == str(record_path) for row in refs):
        return None
    bound = {row['path']: row for row in refs}
    _require(len(bound) == len(refs), 'Managed rollback has duplicate report references')
    metadata = {}

    def document(path, digest=None):
        path = _absolute(path)
        if digest is None:
            _require(str(path) in bound, 'Managed rollback lacks a reviewed report: ' + str(path))
            digest = bound[str(path)]['sha256']
        _require(isinstance(digest, str) and re.fullmatch('[0-9a-f]{64}', digest), 'Managed report digest is invalid')
        # External evidence is explicitly hash-bound, never a deletion target.
        boundary = root if path == root or root in path.parents else path.parent
        _safe_path(path, boundary, mounts)
        _require(stat.S_ISREG(path.lstat().st_mode), 'Managed report must be a regular file')
        before = _stat(path)
        raw = path.read_bytes()
        _require(hashlib.sha256(raw).hexdigest() == digest, 'Managed rollback report bytes differ: ' + str(path))
        _require(_stat(path) == before, 'Managed report changed while reading: ' + str(path))
        metadata[str(path)] = before
        return json.loads(raw)

    record = document(record_path)
    binding = record['review']
    _require(bound.get(binding['path']) == binding, 'Managed review reference differs')
    review = document(binding['path'])
    _require(review.get('schema') == 1 and review.get('kind') == 'managed_drift_recovery' and
             review.get('profile') == 'reviewed-managed-drift-repair-v1', 'Unsupported managed rollback review')
    _require(review['rollback'] == {key: review['approved'][key] for key in ('receipt_sha256', 'assembled_receipt_sha256')},
             'Managed rollback must retain the original approved stack')
    policy = document(r / 'production-before/senluo-policy.json', review['approved']['policy_sha256'])
    approved_path = _absolute(policy['approved_receipt'])
    approved = document(approved_path, review['approved']['receipt_sha256'])
    assembled_ref = approved['assembled_receipt']
    _require(assembled_ref['sha256'] == review['approved']['assembled_receipt_sha256'], 'Original assembled rollback binding differs')
    assembled = document(assembled_ref['path'], assembled_ref['sha256'])
    original = docs['production-before/inventory.json']
    try:
        expected = receipt_inventory(approved)
        _require(expected == receipt_inventory(assembled) == projection(record), 'Trusted rollback differs from original approved payload')
        _require(inventory_sha256(original) == record['observed_inventory_sha256'] == review['observed']['inventory_sha256'] and
                 inventory_sha256(record) == record['trusted_inventory_sha256'], 'Managed rollback inventory binding differs')
    except (AssertionError, KeyError, TypeError) as error:
        raise ValueError('Invalid managed rollback inventory: ' + str(error)) from error
    _require(len(expected['packs']) == review['approved']['pack_count'] and record.get('schema') == 1 and
             record.get('state') == 'prepared' and record.get('database_copied') is False and
             record['receipt_sha256'] == review['rollback']['receipt_sha256'] and
             record['policy_sha256'] == review['approved']['policy_sha256'], 'Trusted rollback source identity differs')
    for side, rows in expected['refs'].items():
        name = 'world_' + side + '_packs.json'
        value = _read(r / 'trusted-pack-rollback' / name, root, mounts)
        _require(value == rows, 'Trusted rollback references differ')

    preserved = review.get('preserved_existing_inputs')
    if preserved is not None:
        _require({k: v for k, v in preserved.items() if k != 'packs'} == {
            'schema': 1, 'kind': 'existing_unattributed_paired_input', 'origin_status': 'unverified_existing_input',
            'original_archive_verified': False, 'latest_stable_verified': False, 'action': 'retain_exact_bytes',
            'definition_namespace': 'kaleidoscope_fishing', 'installation_location': 'world'}, 'Unsupported retained global input')
        pins = preserved['packs']
        _require(len(pins) == 2 and {x['side'] for x in pins.values()} == {'behavior', 'resource'} and
                 set(pins) == set(review['observed']['added_uuids']), 'Retained global pair identity differs')
        observed = {row['uuid']: row for row in original['packs']}
        global_roots = set()
        for uid, pin in pins.items():
            row = observed[uid]
            source = _absolute(pin['global_path'])
            _require(row['side'] == pin['side'] and row['version'] == pin['version'] and row['path'] == str(source) and
                     source.parent.name == pin['side'] + '_packs' and
                     row['files']['manifest.json'] == pin['manifest_sha256'] and files_sha256(row['files']) == pin['files_sha256'],
                     'Retained global pair differs from captured full inventory')
            global_roots.add(source.parent.parent)
        _require(len(global_roots) == 1 and not any(_overlap(p, r) for p in global_roots), 'Global input root differs')
    _require(not docs['deployment-result.json'].get('reviewed_container_recovery'), 'Managed container recovery needs its own retained closure')
    adopted = docs['deployment-result.json'].get('reviewed_identity_migration') is True
    migration_path = r / 'production-identity-migration.json'
    _require((migration_path.exists() or migration_path.is_symlink()) == adopted and
             ((r / 'production-original-db').exists() or (r / 'production-original-db').is_symlink()) == adopted,
             'Managed original database/adoption record differs')
    if adopted:
        migration = _read(migration_path, root, mounts)
        metadata[str(migration_path)] = _stat(migration_path)
        rehearsal_path = r / 'saved-world-identity-migration.json'
        rehearsal = document(rehearsal_path)
        _require(migration.get('state') == 'adopted_stopped' and migration.get('original_database') == str(r / 'production-original-db') and
                 migration.get('proof') == bound[str(rehearsal_path)] and migration.get('database_files') == rehearsal.get('database_files') and
                 rehearsal.get('candidate_receipt_sha256') == docs['deployment-result.json']['assembled_receipt_sha256'],
                 'Managed identity adoption proof differs')
        _require(any(name.startswith('db/') for name in docs['production-before/backup-receipt.json']['files']),
                 'Current original database inventory is empty')
    return metadata


def _expected_pack_files(reviewed, side):
    return {str(Path(pack['uuid']) / rel) for pack in reviewed['packs'] if pack['side'] == side for rel in pack['files']}


def _expected_lock_projection_files(output, root, mounts, removed=()):
    """Return only pack leaves bound by this output's stable lock and build receipt."""
    lock_path = output / 'family-lock.json'
    evidence_path = output / 'build-evidence.json'
    result_path = output / 'candidate-result.json'
    receipt_path = output / 'release-candidate/family-receipt.json'
    for path in (lock_path, evidence_path, result_path, receipt_path):
        _safe_path(path, root, mounts)
        _require(path.is_file() and not path.is_symlink(), 'Stable projection source evidence is missing: ' + str(path))
    lock = _read(lock_path, root, mounts)
    evidence = _read(evidence_path, root, mounts)
    result = _read(result_path, root, mounts)
    receipt = _read(receipt_path, root, mounts)
    receipt_hash = hashlib.sha256(receipt_path.read_bytes()).hexdigest()
    lock_hash = hashlib.sha256(lock_path.read_bytes()).hexdigest()
    _require(evidence.get('candidate_receipt_sha256') == receipt_hash and
             result.get('candidate_receipt_sha256') == receipt_hash and
             result.get('family_lock_sha256') == lock_hash and result.get('schema') == 1 and
             result.get('state') == 'candidate_built_ci_verified',
             'Stable projection candidate evidence hashes differ')
    _require(isinstance(lock, dict) and lock.get('schema') == 1 and
             lock.get('digest_format') == 'senluo-pack-tree-v1' and
             isinstance(lock.get('packs'), list), 'Stable projection lock is invalid')
    _require(isinstance(receipt, dict) and receipt.get('schema') == 1 and
             isinstance(receipt.get('packs'), list) and isinstance(receipt.get('order'), dict) and
             set(receipt['order']) == {'behavior', 'resource'} and
             all(isinstance(receipt['order'][side], list) for side in ('behavior', 'resource')) and
             isinstance(evidence.get('sources'), dict),
             'Stable projection raw family receipt is invalid')
    raw = {(pack.get('side'), pack.get('uuid')): pack for pack in receipt['packs']
           if isinstance(pack, dict)}
    _require(len(raw) == len(receipt['packs']), 'Stable projection receipt repeats or invalidates a pack')
    locked = {(('behavior' if pack.get('kind') == 'behavior' else 'resource'), pack.get('uuid')): pack
              for pack in lock['packs'] if isinstance(pack, dict) and pack.get('kind') in {'behavior', 'resource'}}
    _require(len(locked) == len(lock['packs']) and set(locked) == set(raw),
             'Stable projection lock and raw family receipt pack identities differ')
    for side, uid in raw:
        pack = raw[(side, uid)]
        files = pack.get('files')
        source = pack.get('source')
        _require(isinstance(pack.get('version'), list) and len(pack['version']) == 3 and
                 all(type(part) is int and part >= 0 for part in pack['version']) and
                 isinstance(files, dict) and 'manifest.json' in files and
                 all(isinstance(name, str) and name and '\\' not in name and '\x00' not in name and
                     not Path(name).is_absolute() and '..' not in Path(name).parts and
                     Path(name).as_posix() == name and isinstance(digest, str) and
                     re.fullmatch(r'[0-9a-f]{64}', digest) for name, digest in files.items()) and
                 isinstance(source, dict) and source.get('owner') in
                 {'owned', 'upstream', 'upstream_extended', 'preserved'},
                 'Stable projection receipt pack binding is invalid: ' + str(uid))
    files = set()
    removed = set(removed)
    _require(all(path.startswith('lock-source-projection/') for path in removed),
             'Projection retirement marker contains an out-of-scope path')
    worlds = set()
    for side in ('behavior', 'resource'):
        expected_order = [uid for uid in receipt['order'].get(side, [])]
        _require(len(expected_order) == len(set(expected_order)) and
                 set(expected_order) == {uid for pack_side, uid in raw if pack_side == side},
                 'Stable projection receipt order is incomplete: ' + side)
        for uid in expected_order:
            pack = raw[(side, uid)]
            locked_pack = locked[(side, uid)]
            lock_path = locked_pack.get('path')
            match = (re.fullmatch(r'worlds/([^/]+)/' + side + r'_packs/' + re.escape(uid), lock_path)
                     if isinstance(lock_path, str) else None)
            _require(match is not None and pack.get('version') == locked_pack.get('version') and
                     isinstance(pack.get('files'), dict) and bool(pack['files']),
                     'Stable projection pack metadata differs from its lock: ' + str(uid))
            owner = pack['source']['owner']
            source_owner = pack['source']
            if owner == 'upstream_extended':
                extensions = source_owner.get('reviewed_extensions')
                _require(isinstance(extensions, list) and bool(extensions) and
                         isinstance(extensions[-1], dict),
                         'Stable projection extension source binding is invalid: ' + str(uid))
                source_owner = extensions[-1]
            if owner in {'owned', 'upstream_extended'}:
                _require(isinstance(source_owner.get('repository'), str) and
                         re.fullmatch(r'[0-9a-f]{40}', source_owner.get('commit', '')),
                         'Stable projection Git source binding is invalid: ' + str(uid))
                source_binding = next((row for row in evidence.get('sources', {}).values()
                                       if isinstance(row, dict) and row.get('repository') == source_owner['repository']), None)
                expected_repository = (source_binding.get('remote_repository', source_owner['repository'])
                                       if source_binding else source_owner['repository'])
                if source_binding:
                    _require(source_binding.get('commit') == source_owner['commit'],
                             'Stable projection source commit differs from build evidence: ' + str(uid))
                expected_source = expected_repository + '@' + source_owner['commit']
                _require(locked_pack.get('source') == expected_source,
                         'Stable projection source differs from raw family receipt: ' + str(uid))
            else:
                if owner == 'upstream':
                    _require(type(pack['source'].get('project_id')) is int and pack['source']['project_id'] > 0 and
                             type(pack['source'].get('file_id')) is int and pack['source']['file_id'] > 0 and
                             re.fullmatch(r'[0-9a-f]{64}', pack['source'].get('archive_sha256', '')),
                             'Stable projection author source binding is invalid: ' + str(uid))
                label = locked_pack.get('source')
                if owner == 'preserved' and isinstance(label, str) and label.startswith('third-party: reviewed-input '):
                    # candidate.py labels reviewed local inputs by their complete
                    # receipt file map, rather than claiming they came from LIVE.
                    digest = hashlib.sha256(json.dumps(pack['files'], sort_keys=True, separators=(',', ':')).encode()).hexdigest()
                    _require(label == 'third-party: reviewed-input sha256:' + digest,
                             'Stable projection reviewed-input label differs from receipt: ' + str(uid))
                else:
                    _require(isinstance(label, str) and
                             re.fullmatch(r'third-party: as-installed \d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00', label) is not None,
                             'Stable projection retained-source label is invalid: ' + str(uid))
            world_name = match.group(1)
            worlds.add(world_name)
            pack_root = output / 'lock-source-projection' / locked_pack['path']
            _safe_path(pack_root, root, mounts)
            actual_files = _walk(pack_root, root, mounts)['files']
            pack_removed = {path.removeprefix('lock-source-projection/' + locked_pack['path'] + '/')
                            for path in removed
                            if path.startswith('lock-source-projection/' + locked_pack['path'] + '/')}
            _require(pack_removed <= set(pack['files']) and actual_files == set(pack['files']) - pack_removed,
                     'Stable projection pack file set differs from raw receipt: ' + str(uid))
            digest = hashlib.sha256((lock.get('digest_format', '') + '\0').encode('ascii'))
            for name in sorted(pack['files'], key=lambda item: item.encode('utf-8')):
                expected = pack['files'][name]
                _require(isinstance(expected, str) and re.fullmatch(r'[0-9a-f]{64}', expected),
                         'Stable projection file hash is invalid: ' + str(name))
                if name in pack_removed:
                    continue
                path = pack_root / name
                _safe_path(path, root, mounts)
                state = path.lstat()
                _require(stat.S_ISREG(state.st_mode), 'Stable projection leaf is not a regular file')
                data = path.read_bytes()
                after = path.lstat()
                _require((state.st_dev, state.st_ino, state.st_size, state.st_mtime_ns, state.st_ctime_ns) ==
                         (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
                         and len(data) == state.st_size,
                         'Stable projection file changed while hashing: ' + str(path))
                encoded = name.encode('utf-8')
                digest.update(len(encoded).to_bytes(8, 'big'))
                digest.update(encoded)
                digest.update(state.st_size.to_bytes(8, 'big'))
                file_hash = hashlib.sha256(data).hexdigest()
                _require(file_hash == expected, 'Stable projection file hash differs: ' + str(path))
                digest.update(data)
            _require(bool(pack_removed) or digest.hexdigest() == locked_pack.get('sha256'),
                     'Stable projection pack hash differs from family lock: ' + str(uid))
            files.update(f"lock-source-projection/{locked_pack['path']}/{name}" for name in pack['files'])
    _require(len(worlds) == 1, 'Stable projection packs do not share one world')
    world_name = next(iter(worlds))
    world_root = output / 'lock-source-projection/worlds' / world_name
    for side in ('behavior', 'resource'):
        refs = _read(world_root / f'world_{side}_packs.json', root, mounts)
        expected_refs = [{'pack_id': uid, 'version': raw[(side, uid)]['version']}
                         for uid in receipt['order'][side]]
        _require(refs == expected_refs, 'Stable projection pack selector differs from reviewed order: ' + side)
    return files


def _assert_idle(output, proc_root):
    assert_idle(output, proc_root)
    # A validation process can close an FD between reads while keeping its
    # output/config path in argv and its cwd elsewhere. Preserve it as active.
    prefixes = [str(name) for name in mount_names(output)]
    for process in Path(proc_root).glob('[0-9]*'):
        if process.name == str(os.getpid()):
            continue
        try:
            tokens = (process / 'cmdline').read_bytes().decode(errors='replace').split('\0')
        except OSError:
            continue
        for token in tokens:
            value = token.split('=', 1)[-1]
            if any(value == prefix or value.startswith(prefix + '/') for prefix in prefixes):
                raise RuntimeError('Cleanup output still referenced by an active process: ' + process.name)



def _discover(root, mounts):
    rows = []
    for directory, dirs, files in os.walk(root, followlinks=False):
        p = Path(directory)
        if '.git' in files or '.git' in dirs:
            dirs[:] = []
            continue
        m1_shape = _is_m1_output(p)
        if 'bedrock_server' in files and 'deployment-result.json' not in files and not m1_shape:
            dirs[:] = []
            continue
        # Historic child mounts stay outside discovery and deletion.
        dirs[:] = [d for d in dirs if d not in SKIP and not (p / d).is_symlink() and p / d not in mounts]
        if 'deployment-result.json' in files or m1_shape:
            rows.append(p)
            dirs[:] = []
    return sorted(rows)


def _candidate_build_receipt(receipt):
    """Recognize source-bound bundle metadata without treating it as deployment proof."""
    def digest(value, length=64):
        return isinstance(value, str) and re.fullmatch('[0-9a-f]{%d}' % length, value) is not None
    def git_source(value):
        return (isinstance(value.get('repository'), str) and bool(value['repository']) and
                digest(value.get('commit'), 40) and value.get('working_candidate') is False)
    _require(isinstance(receipt, dict) and receipt.get('schema') == 1 and digest(receipt.get('lock_sha256')) and
             isinstance(receipt.get('packs'), list) and bool(receipt['packs']) and
             isinstance(receipt.get('order'), dict) and set(receipt['order']) == {'behavior', 'resource'},
             'Candidate build receipt requires complete bundle metadata')
    identities = {'behavior': set(), 'resource': set()}
    for pack in receipt['packs']:
        _require(isinstance(pack, dict) and pack.get('side') in identities and isinstance(pack.get('uuid'), str) and
                 re.fullmatch('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', pack['uuid']) and
                 pack['uuid'] not in identities['behavior'] | identities['resource'], 'Candidate build receipt has invalid pack identity')
        identities[pack['side']].add(pack['uuid'])
        _require(isinstance(pack.get('version'), list) and len(pack['version']) == 3 and
                 all(type(v) is int and v >= 0 for v in pack['version']) and isinstance(pack.get('dependencies'), list),
                 'Candidate build receipt requires pack version/dependencies')
        files = pack.get('files')
        _require(isinstance(files, dict) and 'manifest.json' in files and all(
            isinstance(name, str) and name and '\\' not in name and '\x00' not in name and
            not Path(name).is_absolute() and '..' not in Path(name).parts and Path(name).as_posix() == name and digest(value)
            for name, value in files.items()), 'Candidate build receipt requires complete safe file hashes')
        source = pack.get('source')
        _require(isinstance(source, dict), 'Candidate build receipt requires source binding')
        owner = source.get('owner')
        valid = owner == 'owned' and git_source(source)
        if owner in {'upstream', 'upstream_extended'}:
            valid = (all(type(source.get(k)) is int and source[k] > 0 for k in ('project_id', 'file_id')) and
                     digest(source.get('archive_sha256')))
            if owner == 'upstream_extended':
                extensions = source.get('reviewed_extensions')
                valid = valid and isinstance(extensions, list) and bool(extensions) and all(
                    isinstance(e, dict) and git_source(e) and digest(e.get('spec_sha256')) for e in extensions)
        if owner == 'preserved':
            valid = (source.get('role') == 'unchanged_external_dependency' or
                     (source.get('role') in {'curated_retained_input', 'owner_accepted_author_replacement'} and
                      source.get('official_author_release') is False))
        _require(valid, 'Candidate build receipt requires source binding')
    for side, expected in identities.items():
        order = receipt['order'][side]
        _require(isinstance(order, list) and all(isinstance(uid, str) for uid in order) and
                 len(order) == len(set(order)) and set(order) == expected, 'Candidate build receipt pack order differs')


def _copy_digest(path, identity, cache):
    """Hash only regular bytes under the already checked namespace, once per identity."""
    from .cleanup_engine_inputs import leaf_identity
    key = (str(path), *identity)
    if key not in cache:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as source:
            _require(leaf_identity(os.fstat(source.fileno())) == identity, 'Pack changed before comparison')
            digest = hashlib.sha256()
            for block in iter(lambda: source.read(1024 * 1024), b''):
                digest.update(block)
            _require(leaf_identity(os.fstat(source.fileno())) == identity, 'Pack changed during comparison')
        cache[key] = digest.hexdigest()
    _require(leaf_identity(path.lstat()) == identity, 'Pack name changed during comparison')
    return cache[key]


def _retained_pack_candidate(candidate, root, mounts, cache):
    """Bind a complete original candidate; never use a failed copy as its own source."""
    candidate = _absolute(candidate)
    _safe_path(candidate, root, mounts)
    _require(candidate.name == 'release-candidate' and candidate.is_dir() and
             not any((p / '.git').exists() for p in [candidate, *candidate.parents] if p == root or root in p.parents),
             'Retained candidate must be a canonical non-Git candidate directory')
    receipt_path = candidate / 'family-receipt.json'
    receipt = _read(receipt_path, root, mounts)
    _candidate_build_receipt(receipt)
    packs = {pack['uuid']: pack for pack in receipt['packs']}
    files, reports = {}, {}
    for path in [receipt_path, *(candidate / f'world_{side}_packs.json' for side in receipt['order'])]:
        _read(path, root, mounts)
        reports[path.name] = [*_stat(path), path.lstat().st_ctime_ns]
    for side, order in receipt['order'].items():
        selector = _read(candidate / f'world_{side}_packs.json', root, mounts)
        _require(selector == [{'pack_id': uid, 'version': packs[uid]['version']} for uid in order],
                 'Retained candidate selector order differs')
        pack_root = candidate / f'{side}_packs'
        inventory = _walk(pack_root, root, mounts, identities=True)
        expected = {f"{pack['uuid']}/{name}": digest for pack in receipt['packs'] if pack['side'] == side
                    for name, digest in pack['files'].items()}
        _require(inventory['present'] and inventory['files'] == set(expected), 'Retained candidate pack file set differs')
        for name, digest in expected.items():
            _require(_copy_digest(pack_root / name, inventory['file_metadata'][name], cache) == digest,
                     'Retained candidate pack content differs')
        for uid in order:
            header = _read(pack_root / uid / 'manifest.json', root, mounts).get('header', {})
            _require(header.get('uuid') == uid and header.get('version') == packs[uid]['version'],
                     'Retained candidate manifest identity differs')
        files[side] = expected
    return {'path': candidate, 'files': files,
            'binding': {'path': str(candidate), 'receipt_sha256': hashlib.sha256(receipt_path.read_bytes()).hexdigest(),
                        'original_report_metadata': reports}}


def _restored_failure(output, root, mounts):
    release = _read(output / 'release.json', root, mounts)
    before = _read(output / 'servers-before.json', root, mounts)
    _require(release.get('test_delivery_completed') is False and bool(release.get('error')) and
             'recovery_error' in release and release['recovery_error'] is None and
             all(release.get(key) is True for key in
                 ('shared_flock_released_on_exit', 'lease_unchanged', 'server_properties_unchanged')),
             'Failed delivery must have a normal completed recovery')
    for role in ('formal', 'staging'):
        after = release.get(role, {})
        original = before.get(after.get('name'), {})
        _require(bool(original) and after.get('status') in {'STOPPED', 'RUNNING'} and
                 all(after.get(key) == original.get(key) for key in ('name', 'status', 'version')),
                 'Failed delivery server state was not restored')
    return {name: [*_stat(output / name), (output / name).lstat().st_ctime_ns]
            for name in ('release.json', 'servers-before.json')}


def _reviewed_binding(output, root, mounts, manifest, targets=(), retained_candidate=None, comparison_cache=None):
    _safe_path(output, root, mounts)
    _require(output != root and not any((p / '.git').exists() for p in [output, *output.parents] if p == root or root in p.parents),
             'Reviewed output must not be a Git/source ancestor')
    reports = {}
    for name in dict.fromkeys((*REPORTS, 'release-candidate/family-receipt.json', 'report.json', 'native-report.json', 'prelaunch-failure.json', 'launcher-failure.json')):
        path = output / name
        if path.exists():
            _read(path, root, mounts)
            reports[name] = [*_stat(path), path.lstat().st_ctime_ns]
    binding = {'output': str(output), 'reviewed_retirement': manifest,
               'original_report_metadata': reports}
    if retained_candidate is not None:
        _require(all(rel in FAILED_PACK_COPIES for rel in targets), 'Retained candidate only permits failed pack copies')
        candidate = _retained_pack_candidate(retained_candidate, root, mounts,
                                             {} if comparison_cache is None else comparison_cache)
        binding.update(original_failure_metadata=_restored_failure(output, root, mounts),
                       retained_candidate=candidate['binding'])
        return binding
    if 'lock-source-projection' in targets:
        result = output / 'candidate-result.json'
        _safe_path(result, root, mounts)
        _require(result.is_file() and not result.is_symlink(),
                 'Stable projection candidate result is missing')
        binding['stable_projection_candidate_result_metadata'] = [*_stat(result), result.lstat().st_ctime_ns]
    if 'deployment-result.json' not in reports and 'build-evidence.json' not in reports:
        _require('release-candidate/family-receipt.json' in reports,
                 'Explicit output requires an existing deployment/build record')
        _candidate_build_receipt(_read(output / 'release-candidate/family-receipt.json', root, mounts))
        binding['candidate_only'] = True
    return binding


def _explicit_marker_path(output, targets):
    if 'lock-source-projection' in targets:
        return output / 'lock-source-projection-retirement.json'
    return output / EXPLICIT_MARKER


def _reviewed_target(target, relative, output, root, mounts, retired_files=(), retained_candidate=None, comparison_cache=None):
    from .cleanup_engine_inputs import target_metadata, leaf_identity, database_file, pack_asset_file
    metadata = target_metadata(target, root, mounts, generated_file=True)
    if metadata is None:
        return None
    if target.is_file():
        metadata['leaf_identity'] = leaf_identity(target.lstat())
        return metadata
    names = metadata['files']
    if relative in FAILED_PACK_COPIES:
        cache = {} if comparison_cache is None else comparison_cache
        candidate = _retained_pack_candidate(retained_candidate, root, mounts, cache)
        side = 'behavior' if relative == 'failed-behavior_packs' else 'resource'
        expected = candidate['files'][side]
        # The folder name alone cannot establish a pack identity. A manifest
        # removed by this bound marker remains valid when resuming an unlink.
        known = set()
        for uid in {Path(name).parts[0] for name in expected}:
            manifest = uid + '/manifest.json'
            if (relative + '/' + manifest in retired_files or
                    (manifest in metadata['file_metadata'] and
                     _copy_digest(target / manifest, metadata['file_metadata'][manifest], cache) == expected[manifest])):
                known.add(uid)
        names = [name for name in names if name in expected and Path(name).parts[0] in known and
                 _copy_digest(target / name, metadata['file_metadata'][name], cache) == expected[name]]
    elif relative.endswith('/db'):
        names = [name for name in names if len(Path(name).parts) == 1 and database_file(Path(name))]
    elif relative == 'lock-source-projection':
        projection_removed = [path for path in retired_files if path.startswith(relative + '/')]
        expected = _expected_lock_projection_files(output, root, mounts, projection_removed)
        names = [name for name in names if f'{relative}/{name}' in expected]
        _require({f'{relative}/{name}' for name in names} | set(projection_removed) == expected,
                 'Stable projection is missing reviewed pack files')
    elif relative.startswith('release-candidate/'):
        receipt = _read(output / 'release-candidate/family-receipt.json', root, mounts)
        side = 'behavior' if relative.endswith('behavior_packs') else 'resource'
        expected = _expected_pack_files(receipt, side)
        names = [name for name in names if name in expected]
    elif relative not in BACKUPS:
        side = 'behavior_packs' if relative.endswith('behavior_packs') else 'resource_packs'
        names = [name for name in names if pack_asset_file((side, *Path(name).parts))]
    return _select_copy_files(metadata, names)


def _select_copy_files(metadata, names):
    metadata['selected_files'] = names
    seen, selected_bytes = set(), 0
    for name in names:
        identity = tuple(metadata['file_metadata'][name][:2])
        if identity not in seen:
            seen.add(identity)
            selected_bytes += metadata['file_allocated_bytes'][name]
    metadata['selected_allocated_bytes'] = selected_bytes
    return metadata


def _reviewed_plan(result, path, root, mounts, protected, references, proc_root):
    path = _absolute(path)
    _require(not any((p / '.git').is_file() or (p / '.git/HEAD').exists() for p in path.parents), 'Retirement list must be outside Git')
    value = _read(path, path.parent, mounts)
    _require(isinstance(value, dict) and set(value) == {'schema', 'outputs'} and value['schema'] == 1 and
             isinstance(value['outputs'], list), 'Expected schema 1 and explicit outputs')
    manifest = {'path': str(path), 'metadata': [*_stat(path), path.lstat().st_ctime_ns]}
    _require(result['rollback_retention_ready'], 'Current recovery points are not protected')
    rows = []
    seen = set()
    guards, lease = _context(protected, result['lease'], references)
    candidates = [_absolute(entry['retained_candidate']) for entry in value['outputs']
                  if isinstance(entry, dict) and 'retained_candidate' in entry]
    guards = sorted(set(guards) | set(candidates))
    comparison_cache = {}
    _require(lease.get('state') != 'active', 'Active maintenance lease')
    for entry in value['outputs']:
        _require(isinstance(entry, dict) and set(entry) in ({'output', 'reason', 'targets'},
                 {'output', 'reason', 'targets', 'retained_candidate'}), 'Each output requires output/reason/targets and optional retained_candidate')
        output = _absolute(entry['output'])
        _require(str(output) not in seen, 'Duplicate retirement output')
        _require(isinstance(entry['reason'], str) and bool(entry['reason'].strip()), 'Specific retirement reason required')
        targets = entry['targets']
        _require(isinstance(targets, list) and targets and len(set(targets)) == len(targets) and
                 all(isinstance(rel, str) and rel in COPIES + BACKUPS + ENGINE_INPUTS + FAILED_PACK_COPIES + ('lock-source-projection',) for rel in targets),
                 'Targets must be exact canonical generated copies/engine inputs')
        candidate = entry.get('retained_candidate')
        _require((candidate is not None and all(rel in FAILED_PACK_COPIES for rel in targets)) or
                 (candidate is None and not any(rel in FAILED_PACK_COPIES for rel in targets)),
                 'Failed pack copies require a separate retained_candidate and cannot mix scopes')
        _require(not any(_overlap(output, g) for g in guards), 'Current source/evidence/configuration reference')
        binding = _reviewed_binding(output, root, mounts, manifest, targets, candidate, comparison_cache)
        _require(not binding.get('candidate_only') or all(rel in COPIES[:2] for rel in targets),
                 'Receipt-only candidate permits only release-candidate pack copies')
        source_paths = list(_paths(_read(output / 'build-evidence.json', root, mounts).get('sources', {}))) if (output / 'build-evidence.json').exists() else []
        _assert_idle(output, proc_root)
        marker_path = _explicit_marker_path(output, targets)
        marker = _read(marker_path, root, mounts) if marker_path.exists() else None
        if marker is not None:
            _require(marker.get('metadata_binding') == binding and marker.get('targets') == targets,
                     'Retirement marker changed')
        retired_files = marker.get('removed', []) if marker else []
        projection_removed = {path for path in retired_files
                              if path.startswith('lock-source-projection/')}
        if projection_removed:
            expected_projection = _expected_lock_projection_files(output, root, mounts, projection_removed)
            _require(projection_removed <= expected_projection,
                     'Projection retirement marker lists an unreviewed file')
        selected = []
        for rel in targets:
            target = output / rel
            _require(not any(_overlap(target, g) for g in guards + source_paths + [path]), 'Target overlaps preserved evidence/source/retirement list')
            _safe_path(target, root, mounts)
            if not target.exists():
                continue
            if target.is_file():
                _require(target.name == 'bedrock_server' and rel in ENGINE_INPUTS, 'Only an isolated executable is a file target')
            metadata = _reviewed_target(target, rel, output, root, mounts, retired_files, candidate, comparison_cache)
            # Empty/unselected directories are still existing declared scopes.
            # Bind their namespace and full metadata so execution can finish a
            # no-op scope without accepting a leaf that appeared after planning.
            if metadata is not None:
                selected.append({'relative': rel, 'path': str(target),
                                 'allocated_bytes': metadata.get('selected_allocated_bytes', metadata['allocated_bytes']), 'metadata': metadata})
        # Completed zero-leaf scopes need no further retirement. A partial or
        # absent marker still needs execution to close its bound empty scopes.
        if selected and not any(target['metadata'].get('files') is None or target['metadata']['selected_files'] for target in selected):
            if marker is not None:
                if marker.get('state') == 'pruned' and marker.get('candidate_closed') is True and set(targets) <= set(marker.get('retired_scopes', [])):
                    selected = []
        rows.append({'output': str(output), 'retained': [], 'delete': selected,
                     'retirement_targets': targets, 'binding': binding,
                     'explicit_retirement': {'reason': entry['reason'], 'manifest': manifest,
                                             **({'retained_candidate': str(candidate)} if candidate is not None else {})},
                     'state': 'eligible' if selected else 'no_remaining_copies',
                     'reason': 'Explicitly retired superseded output; original failure/evidence retained'})
        seen.add(str(output))
    result.update(outputs=rows, reviewed_retirements=manifest, protected=[str(p) for p in guards],
                  estimated_allocated_bytes=sum(t['allocated_bytes'] for row in rows for t in row['delete']))
    return result


def _disk(root):
    d = shutil.disk_usage(root)
    return {'total_bytes': d.total, 'used_bytes': d.used, 'free_bytes': d.free}


def _run_pack_targets(run, mounts):
    """Find actual pack directories below transient assembly directories."""
    def walk_failed(error):
        raise error

    for directory, dirs, files in os.walk(run, onerror=walk_failed):
        path = Path(directory)
        if '.git' in dirs or '.git' in files:
            dirs[:] = []
            continue
        transient = any(parent.name in RUN_INTERMEDIATES for parent in (path, *path.parents)
                        if parent != run and run in parent.parents)
        if transient and 'manifest.json' in files:
            yield path
            dirs[:] = []
            continue
        dirs[:] = sorted(name for name in dirs if (name not in SKIP or name in RUN_INTERMEDIATES or transient)
                         and not (path / name).is_symlink() and path / name not in mounts)


def _intermediate_metadata(target, root, mounts, modified_before):
    from .cleanup_engine_inputs import target_metadata
    manifest = _read(target / 'manifest.json', root, mounts)
    _require(isinstance(manifest, dict) and isinstance(manifest.get('header'), dict) and
             isinstance(manifest['header'].get('uuid'), str) and isinstance(manifest.get('modules'), list),
             'Intermediate does not contain a Bedrock pack')
    metadata = target_metadata(target, root, mounts, generated_file=True)
    _require(metadata is not None and 'manifest.json' in metadata['file_metadata'],
             'Generated pack disappeared during planning')
    _require(not any((target / name).lstat().st_mtime_ns > modified_before
                     for name in metadata['directory_metadata']) and
             not any(identity[3] > modified_before for identity in metadata['file_metadata'].values()),
             'Pack or input was modified in the last 72 hours')
    def is_record(name):
        path = Path(name)
        return path.suffix.lower() in {'.md', '.log'} or (
            path.suffix.lower() == '.json' and 'receipt' in path.stem.lower()
        )

    names = [name for name in metadata['files'] if name != 'manifest.json' and not is_record(name)]
    # Keep the pack discoverable if an unlink fails partway through.
    return _select_copy_files(metadata, [*names, 'manifest.json'])


def _run_intermediate_rows(root, mounts, guards, lease, recovery_ready, proc_root):
    runs = root / 'runs'
    if not runs.is_dir() or runs.is_symlink() or runs in mounts:
        return []
    rows = []
    modified_before = time.time_ns() - INTERMEDIATE_AGE_NS
    for run in sorted(runs.iterdir()):
        if not run.is_dir():
            continue
        row = {'output': str(run), 'kind': 'run_intermediates', 'delete': [], 'retained': [], 'state': 'preserved'}
        rows.append(row)
        if run.is_symlink() or run in mounts:
            row['reason'] = 'Linked or mounted run'
        elif any(guard == run or guard in run.parents for guard in guards):
            row['reason'] = 'Run is protected by a current maintenance root'
        elif lease.get('state') == 'active':
            row['reason'] = 'Active maintenance lease'
        elif not recovery_ready:
            row['reason'] = 'Current recovery points are not protected'
        else:
            try:
                _assert_idle(run, proc_root)
                for target in _run_pack_targets(run, mounts):
                    try:
                        _require(not any(_overlap(target, guard) for guard in guards),
                                 'Pack is protected by a current maintenance root')
                        metadata = _intermediate_metadata(target, root, mounts, modified_before)
                        records = sorted(set(metadata['files']) - set(metadata['selected_files']))
                        row['retained'].extend({'path': str(target / name), 'reason': 'Record inside generated pack'}
                                               for name in records)
                        if metadata['selected_files']:
                            row['delete'].append({'relative': target.relative_to(run).as_posix(), 'path': str(target),
                                                  'allocated_bytes': metadata['selected_allocated_bytes'],
                                                  'metadata': metadata})
                    except (OSError, ValueError) as error:
                        row['retained'].append({'path': str(target), 'reason': str(error)})
                if row['delete']:
                    info = run.lstat()
                    row.update(state='eligible', reason='Idle run with superseded pack inputs',
                               binding={'run': [info.st_dev, info.st_ino, info.st_mode]},
                               retirement_targets=[target['relative'] for target in row['delete']])
                else:
                    row['reason'] = 'No eligible generated pack inputs'
            except (OSError, ValueError, RuntimeError) as error:
                row.update(delete=[], reason=str(error))
    return rows


def _retire_run_pack(target, expected, root, mounts, ledger, removed):
    from .cleanup_engine_inputs import matching_target, unlink_selected
    metadata = _intermediate_metadata(target, root, mounts, time.time_ns() - INTERMEDIATE_AGE_NS)
    _require(matching_target(metadata, expected, ledger), 'Generated pack changed after planning')
    unlink_selected(metadata, root, ledger, removed)
    records = set(metadata['files']) - set(metadata['selected_files'])
    keep_dirs = {parent.as_posix() for name in records for parent in Path(name).parents}
    removable_dirs = set(metadata['directory_metadata']) - keep_dirs
    for relative in sorted(removable_dirs, key=lambda name: (-len(Path(name).parts), name)):
        path = target / relative
        _safe_path(path, root, mounts)
        info = path.lstat()
        _require([info.st_dev, info.st_ino, info.st_mode] == metadata['directory_metadata'][relative],
                 'Generated pack directory changed during cleanup')
        path.rmdir()
    return not records


def plan(root, *, protected=(), lease=None, references=(), world_backup_state=None, missing_references=(),
         recovery_ready=True, retire_outputs=None, proc_root=Path('/proc')):
    """Read-only plan based on the currently protected recovery points."""
    root = _absolute(root)
    mounts = _mount_paths()
    _safe_path(root, root, mounts)
    _require(root.is_dir() and not root.is_symlink(), 'Configured retention root must be a real directory')
    guards, lease_state = _context(protected, lease, references)
    outputs = []
    if retire_outputs is None:
        for output in _discover(root, mounts):
            row = {'output': str(output), 'retained': [], 'delete': [], 'state': 'preserved'}
            outputs.append(row)
            if _is_m1_output(output):
                row.update(kind='m1_live_deployment', reason='M1 recovery or rehearsal output is retained whole')
        run_rows = _run_intermediate_rows(root, mounts, guards, lease_state, recovery_ready, proc_root)
        discovered_runs = {row['output'] for row in run_rows}
        outputs = [row for row in outputs if row['output'] not in discovered_runs]
    else:
        run_rows = []
    proof = None
    for row in outputs:
        # Release the previous document graph before loading the next proof.
        proof = None
        r = Path(row['output'])
        if 'reason' in row:
            continue
        if any(_overlap(r, g) for g in guards):
            row['reason'] = 'Referenced by current live/source/policy/config/archive/lease context'
            continue
        if lease_state.get('state') == 'active':
            row['reason'] = 'Active maintenance lease; cleanup is read-only'
            continue
        if not recovery_ready:
            row['reason'] = 'Current recovery points are not protected'
            continue
        try:
            proof = _proof(r, root, mounts)
            row['binding'] = proof['identity']
        except (OSError, ValueError, KeyError, TypeError) as error:
            row['reason'] = 'Incomplete, failed or mismatched deployment metadata: ' + str(error)
            continue
        marker = None
        try:
            _assert_idle(r, proc_root)
            if (r / MARKER).exists():
                marker = _read(r / MARKER, root, mounts)
                _require(marker.get('metadata_binding') == proof['identity'] and marker.get('state') in {'pruning', 'partial', 'pruned'}, 'Retirement marker binding differs')
                _require(marker.get('candidate_closed') is True, 'Retirement marker does not close candidate')
                if marker['state'] == 'pruned':
                    row['state'], row['reason'] = 'already_retired', 'Canonical copies already retired'
                    continue
            # The run scan owns automatic cleanup under runs/. Keep any
            # existing closed marker above, but leave other QA data alone.
            if r.is_relative_to(root / 'runs'):
                row['reason'] = 'Only pack intermediates are eligible for automatic cleanup inside runs'
                continue
            allowed = list(COPIES)
            if marker:
                _require(all(rel in allowed or (rel in COPIES + BACKUPS and not (r / rel).exists()) for rel in marker.get('targets', [])), 'Previously bound retirement scope is no longer allowed')
                allowed = marker['targets']
            pending = []
            for rel in allowed:
                target = r / rel
                _require(not any(_overlap(target, g) for g in guards), 'Copy overlaps an external reference')
                info = _walk(target, root, mounts)
                if not info['present']:
                    continue
                if not marker:
                    if rel.endswith(('behavior_packs', 'resource_packs')):
                        side = 'behavior' if rel.endswith('behavior_packs') else 'resource'
                        _require(info['files'] == _expected_pack_files(proof['docs']['reviewed-family-receipt.json'], side), 'Pack copy file set differs from reviewed candidate: ' + rel)
                pending.append({'relative': rel, 'path': str(target), 'allocated_bytes': info['allocated_bytes']})
            row['delete'] = pending
            row['retirement_targets'] = marker['targets'] if marker else [p['relative'] for p in pending]
            row['state'] = 'eligible' if pending or marker else 'no_remaining_copies'
            row['reason'] = 'Successful retired deployment; original reports remain'
            if (r / 'production-original-db').exists():
                row['retained'].append({'path': str(r / 'production-original-db'), 'reason': 'Ownership/container migration original database is never in cleanup scope'})
        except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
            row['delete'] = []
            row['reason'] = 'Unsafe, active or unknown copies preserved: ' + str(error)
    outputs.extend(run_rows)
    result = {'schema': 1, 'execute': False, 'root': str(root),
            'protected': [str(p) for p in guards], 'lease': str(lease) if not isinstance(lease, dict) and lease is not None else lease,
            'active_lease': lease_state.get('state') == 'active',
            'missing_references': sorted(map(str, missing_references)),
            'rollback_retention_ready': recovery_ready, 'outputs': outputs,
            'world_backup_state': str(world_backup_state) if world_backup_state is not None else None,
            'disk_before': _disk(root), 'estimated_allocated_bytes': sum(p['allocated_bytes'] for row in outputs for p in row['delete']),
            'estimate_note': 'Allocated metadata estimate; shared hardlinks may not free these bytes. Actual filesystem free space is recorded after execution.'}
    if retire_outputs is not None:
        return _reviewed_plan(result, retire_outputs, root, mounts, guards, references, proc_root)
    return result


def _save(path, data):
    if path.is_symlink():
        raise ValueError('Retirement marker must not be a symlink')
    # Never overwrite a preexisting temporary file or hardlink to another input.
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent,
                                     prefix='.retired-copies-', suffix='.json', delete=False) as output:
        tmp = Path(output.name)
        json.dump(data, output, indent=2)
        output.write('\n')
        output.flush()
        os.fsync(output.fileno())
    os.replace(tmp, path)


def _selection(planned):
    return {row['output']: {'binding': row['binding'], 'targets': row['retirement_targets'],
                          'explicit_retirement': row.get('explicit_retirement'),
                          'kind': row.get('kind'),
                          'target_metadata': {t['relative']: t.get('metadata') for t in row['delete']}}
            for row in planned['outputs'] if row['state'] == 'eligible'}


def reviewed_output_summaries(outputs):
    """Keep full target identities in memory, not in repeated JSON reports."""
    return [{**{key: row[key] for key in ('output', 'kind', 'state', 'reason', 'binding', 'retirement_targets') if key in row},
             'retained': row.get('retained', []),
             'delete': [{**{key: target[key] for key in ('relative', 'path', 'allocated_bytes')},
                         'selected_file_count': (len(target['metadata'].get('selected_files', []))
                                                 if target.get('metadata', {}).get('files') is not None else 1)}
                        for target in row['delete']]} for row in outputs]


def execute(planned, *, protected=(), lease=None, references=(), world_backup_state=None, missing_references=(),
            recovery_ready=True, context=None, proc_root=Path('/proc')):
    """Caller holds maintenance lock. Replan/compare before any destructive action.

    context() refreshes external guards and lease before planning and every target.
    A partially removed target can resume only under its original metadata binding.
    """
    _require(planned.get('schema') == 1 and planned.get('execute') is False, 'A read-only canonical retention plan is required')
    _require(not planned.get('read_only_summary_not_executable_plan'), 'CLI summary is not an executable retention plan')
    root = _absolute(planned['root'])
    def current():
        values = {'protected': protected, 'lease': lease, 'references': references,
                  'world_backup_state': world_backup_state, 'missing_references': missing_references,
                  'recovery_ready': recovery_ready}
        if context is not None:
            values.update(context())
        return values
    values = current()
    fresh = plan(root, proc_root=proc_root,
                 retire_outputs=planned.get('reviewed_retirements', {}).get('path'), **values)
    _require(not fresh['active_lease'], 'Maintenance lease became active before cleanup')
    _require(planned['world_backup_state'] == fresh['world_backup_state'] and
             planned['rollback_retention_ready'] == fresh['rollback_retention_ready'],
             'Current recovery points changed; inspect a fresh read-only plan')
    selected, now_selected = _selection(planned), _selection(fresh)
    # A job becoming idle may make another output eligible. It was not in the
    # reviewed plan, so defer it. Every originally selected output must still
    # have exactly the same binding and target scope before any deletion.
    _require(all(value == now_selected.get(output) for output, value in selected.items()),
             'Retention plan changed; inspect a fresh read-only plan')
    has_pack_targets = any(row['kind'] == 'run_intermediates' for row in selected.values())
    result = {'schema': 1, 'execute': True, 'root': str(root), 'state': 'completed',
              'disk_before': _disk(root), 'deleted': [],
              'retained': (reviewed_output_summaries(fresh['outputs'])
                           if fresh.get('reviewed_retirements') or has_pack_targets else fresh['outputs']),
              'errors': [],
              'newly_eligible_deferred': sorted(set(now_selected) - set(selected))}
    # Reuse the existing exact unlink ledger for shared QA executables.
    from .cleanup_engine_inputs import UnlinkLedger
    unlink_ledger = UnlinkLedger()
    comparison_cache = {}
    retained_candidates = [Path(row['explicit_retirement']['retained_candidate']) for row in selected.values()
                           if (row.get('explicit_retirement') or {}).get('retained_candidate')]
    for output, row in selected.items():
        r, mounts = Path(output), _mount_paths()
        if row['kind'] == 'run_intermediates':
            removed_files = []
            try:
                for rel in row['targets']:
                    removed_files.clear()
                    values = current()
                    guards, lease_state = _context(values['protected'], values['lease'], values['references'])
                    _require(values['recovery_ready'] and lease_state.get('state') != 'active',
                             'Maintenance lease or recovery protection changed')
                    target = r / rel
                    _require(not any(_overlap(target, guard) for guard in [*guards, *retained_candidates]),
                             'Generated pack became externally referenced')
                    _safe_path(r, root, mounts)
                    info = r.lstat()
                    _require([info.st_dev, info.st_ino, info.st_mode] == row['binding']['run'],
                             'Run changed after planning')
                    _assert_idle(r, proc_root)
                    removed_directory = _retire_run_pack(target, row['target_metadata'][rel], root,
                                                         _mount_paths(), unlink_ledger, removed_files.append)
                    result['deleted'].extend([str(target)] if removed_directory else removed_files)
            except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
                result['state'] = 'partial'
                result['deleted'].extend(removed_files)
                result['errors'].append({'output': str(r), 'error': str(error)})
                break
            continue
        explicit = row.get('explicit_retirement')
        marker_path = _explicit_marker_path(r, row['targets']) if explicit else r / MARKER
        marker, owned_marker = None, False
        removed_leaves = set()
        try:
            marker = _read(marker_path, root, mounts) if marker_path.exists() else {
                'schema': 1, 'state': 'pruning', 'created_at': _now(),
                'candidate_closed': True, 'cannot_resume_or_redeploy': True,
                'metadata_binding': row['binding'], 'targets': row['targets'], 'removed': [],
                **({'retired_scopes': []} if explicit else {}),
                **({'reviewed_retirement': explicit} if explicit else {})}
            _require(marker['metadata_binding'] == row['binding'] and marker['targets'] == row['targets'], 'Retirement marker changed')
            _save(marker_path, marker)
            owned_marker = True
            removed_leaves = set(marker['removed'])
            for rel in row['targets']:
                values = current()
                guards, lease_state = _context(values.get('protected', ()), values.get('lease'), values.get('references', ()))
                guards = sorted(set(guards) | set(retained_candidates))
                _require(lease_state.get('state') != 'active', 'Maintenance lease became active during cleanup')
                _require(values['recovery_ready'], 'Current recovery points are not protected')
                _require(not any(_overlap(r, g) for g in guards), 'Cleanup output became externally referenced')
                mounts = _mount_paths()
                candidate = explicit.get('retained_candidate') if explicit else None
                binding = (_reviewed_binding(r, root, mounts, explicit['manifest'], row['targets'], candidate, comparison_cache) if explicit else _proof(r, root, mounts)['identity'])
                if explicit:
                    manifest = Path(explicit['manifest']['path'])
                    _require([*_stat(manifest), manifest.lstat().st_ctime_ns] == explicit['manifest']['metadata'], 'Retirement list changed')
                _require(binding == row['binding'], 'Deployment metadata changed during cleanup')
                _assert_idle(r, proc_root)
                target = r / rel
                _require(rel in COPIES + (BACKUPS + ENGINE_INPUTS + FAILED_PACK_COPIES + ('lock-source-projection',) if explicit else ()) or (rel in BACKUPS and not (r / rel).exists()), 'Target outside canonical deletion scope')
                _require(not any(_overlap(target, g) for g in guards), 'Target became externally referenced')
                _safe_path(target, root, mounts)
                metadata = None
                if target.exists() and explicit:
                    from .cleanup_engine_inputs import matching_target
                    metadata = _reviewed_target(target, rel, r, root, mounts, marker.get('removed', []), candidate, comparison_cache)
                    expected = row['target_metadata'].get(rel)
                    _require(expected is not None, 'Unplanned target appeared')
                    if target.is_file():
                        unlink_ledger.verify(expected['leaf_identity'], target.lstat(), target)
                    else:
                        _require(matching_target(metadata, expected, unlink_ledger), 'Selected generated files changed')
                if not explicit:
                    _walk(target, root, mounts)
                existed = target.exists()
                if existed:
                    if explicit:
                        from .cleanup_engine_inputs import unlink_selected
                        def removed(leaf):
                            result['deleted'].append(leaf)
                            relative = str(Path(leaf).relative_to(r))
                            if relative not in removed_leaves:
                                marker['removed'].append(relative)
                                removed_leaves.add(relative)
                        if target.is_file():
                            descriptor = os.open(target, os.O_RDONLY | os.O_NOFOLLOW)
                            try:
                                before = os.fstat(descriptor)
                                unlink_ledger.verify(expected['leaf_identity'], before, target)
                                _require([*_stat(target), target.lstat().st_ctime_ns, target.lstat().st_nlink] == [before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns, before.st_nlink], 'Selected executable name changed')
                                target.unlink()
                                removed(str(target))
                                unlink_ledger.record(before, os.fstat(descriptor), target)
                            finally:
                                os.close(descriptor)
                        else:
                            unlink_selected(metadata, root, unlink_ledger, removed)
                        if rel not in marker['retired_scopes']:
                            marker['retired_scopes'].append(rel)
                    else:
                        shutil.rmtree(target)
                        result['deleted'].append(str(target))
                        if rel not in marker['removed']:
                            marker['removed'].append(rel)
                _save(marker_path, marker)
            marker.update(state='pruned', completed_at=_now())
            _save(marker_path, marker)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
            result['state'] = 'partial'
            result['errors'].append({'output': str(r), 'error': str(error)})
            if owned_marker and marker_path.exists() and not marker_path.is_symlink():
                marker.update(state='partial', last_error=str(error), interrupted_at=_now())
                _save(marker_path, marker)
            break
    result['disk_after'] = _disk(root)
    result['observed_free_bytes_change'] = result['disk_after']['free_bytes'] - result['disk_before']['free_bytes']
    return result
