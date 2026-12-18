"""Bound new disk allocations and remove redundant packs from permanently closed QA engines."""
import filecmp
import json
import os
from pathlib import Path
import shutil
import stat

GIB = 1024 ** 3
# Owner 2026-10-11: reserve actual deployment copies plus operating headroom,
# rather than blocking a small development update on an arbitrary 15 GiB floor.
RESERVE = 2 * GIB


def allocated(root):
    """One metadata pass, count hardlinks once; never read/hash world content."""
    seen = set()
    total = 0
    for directory, dirs, files in os.walk(root, followlinks=False):
        for name in [*dirs, *files]:
            info = (Path(directory) / name).lstat()
            key = info.st_dev, info.st_ino
            if key not in seen:
                seen.add(key)
                total += info.st_blocks * 512
    return total


def deployment_allocation(world, candidate, *, identity_migration=False, container_recovery=False, native_actor_recovery=False):
    """Peak growth: one backup, one saved-world rehearsal, one candidate copy.

    The rehearsal pack copy is pruned before installation staging, and retired
    live packs move into rollback by rename. Neither needs another full world.
    UUID migration and container repair keep their actual extra database copies.
    """
    world = Path(world)
    full = allocated(world)
    pack_bytes = sum(allocated(world / side) for side in ['behavior_packs', 'resource_packs'])
    data = max(0, full - pack_bytes)
    additional = full + data + allocated(candidate)
    if identity_migration:
        additional += full + allocated(world / 'db')
    if container_recovery or native_actor_recovery:
        additional += allocated(world / 'db')
    return additional


def require_space(output, stage, additional=0):
    free = shutil.disk_usage(output).free
    required = RESERVE + additional
    if free < required:
        raise RuntimeError(f'{stage} needs {required / GIB:.1f} GiB free including a 2 GiB reserve; '
                           f'only {free / GIB:.1f} GiB remains. Delete retired copies with cleanup-copies before retrying; '
                           'live is not stopped by this preflight.')
    return {'stage': stage, 'available_bytes': free, 'required_bytes': required}


def mount_table():
    """(device, path inside that filesystem, mount point) for every current mount."""
    rows = []
    for line in Path('/proc/self/mountinfo').read_text().splitlines():
        device, inside, point = line.split()[2:5]
        for escaped, actual in [('\\040', ' '), ('\\011', '\t'), ('\\012', '\n'), ('\\134', '\\')]:
            inside, point = inside.replace(escaped, actual), point.replace(escaped, actual)
        rows.append((device, Path(inside), Path(point)))
    return rows


def mount_names(path, table=None):
    """Every absolute name of path, because resolve() does not cross bind mounts."""
    path = Path(path)
    table = mount_table() if table is None else table
    names = {path}
    holders = [row for row in table if path.is_relative_to(row[2])]
    if holders:
        # The deepest mount holds the path; a later row covers an earlier one.
        device, inside, point = max(reversed(holders), key=lambda row: len(row[2].parts))
        actual = inside / path.relative_to(point)
        names.update(other_point / actual.relative_to(other_inside) for other, other_inside, other_point in table
                     if other == device and actual.is_relative_to(other_inside))
    return names


def assert_idle(engine, proc_root=Path('/proc')):
    prefixes = [str(name) for name in mount_names(engine.resolve())]
    for process in proc_root.glob('[0-9]*'):
        if process.name == str(os.getpid()):
            continue
        for entry in [process / 'cwd', process / 'exe', *(process / 'fd').glob('*')]:
            try:
                target = os.readlink(entry)
            except OSError:
                continue
            if any(target == prefix or target.startswith(prefix + '/') for prefix in prefixes):
                raise RuntimeError('QA engine still has an active process: ' + process.name)


def prune_closed_packs(candidate, world, report, receipt_sha256):
    """Never remove DBs, backups, live packs or overlays. Closed engines cannot restart.

    Caller has just audited this exact candidate after both native runs. This
    single byte comparison is the deletion boundary, not another hash inventory.
    The candidate remains the immutable pack copy for this completed QA.
    """
    candidate, world = Path(candidate), Path(world)
    if world.name not in {'Family QA', 'Saved World QA'} or world.parent.name != 'worlds':
        raise ValueError('Only canonical QA worlds may be compacted')
    engine = world.parent.parent
    if candidate.parent != engine.parent or candidate == world:
        raise ValueError('QA and candidate must belong to the same isolated output')
    if not report.get('bds'):
        raise ValueError('Exact completed native evidence is required')
    if report.get('candidate_receipt_sha256') != receipt_sha256:
        raise ValueError('Candidate receipt does not match native evidence')
    if [run.get('phase') for run in report.get('runs', [])] != ['first', 'restart'] or not all(run.get('ok') is True for run in report['runs']):
        raise ValueError('Both successful native phases are required before deletion')
    if report.get('test_only_overlays') != []:
        try:
            from family_update.fishing_native_observer import validate_native_evidence
            verified=validate_native_evidence(report)
            if not verified or verified.get('ok') is not True:raise ValueError('Missing exact Fishing observer proof')
        except (AssertionError,KeyError,OSError,ValueError) as error:
            raise ValueError('Exact completed and removed Fishing observer evidence is required') from error
    assert_idle(engine)
    for side in ['behavior_packs', 'resource_packs']:
        source, target = candidate / side, world / side
        def inventory(root):
            if root.is_symlink() or not root.is_dir():
                raise ValueError('QA pack root must be a real directory')
            paths = {}
            for p in root.rglob('*'):
                info = p.lstat()
                if stat.S_ISLNK(info.st_mode) or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
                    raise ValueError('Non-regular QA pack entry: ' + str(p))
                if stat.S_ISREG(info.st_mode):
                    paths[p.relative_to(root)] = (p, info)
            return paths
        expected, actual = inventory(source), inventory(target)
        if expected.keys() != actual.keys():
            raise ValueError('QA pack file set differs from candidate')
        for rel, (src, left) in expected.items():
            dst, right = actual[rel]
            if (left.st_dev, left.st_uid, left.st_gid, stat.S_IMODE(left.st_mode), left.st_mtime_ns) != (
                    right.st_dev, right.st_uid, right.st_gid, stat.S_IMODE(right.st_mode), right.st_mtime_ns):
                raise ValueError('QA pack metadata differs from candidate: ' + str(dst))
            if os.path.samefile(src, dst):
                continue
            if not filecmp.cmp(src, dst, shallow=False):
                raise ValueError('QA pack content differs from candidate: ' + str(dst))
    # Reject all mismatches before modifying any path. Mark closed first so an
    # interrupted cleanup cannot let another canonical run restart this world.
    marker = engine / 'packs-pruned.json'
    proof = {'schema': 1, 'candidate': str(candidate), 'world': str(world),
             'candidate_receipt_sha256': receipt_sha256, 'native_engine_closed': True,
             'database_and_backup_removed': False, 'removed_pack_directories': [],
             'state': 'pruning'}
    marker.write_text(json.dumps(proof, indent=2) + '\n')
    for side in ['behavior_packs', 'resource_packs']:
        shutil.rmtree(world / side)
        proof['removed_pack_directories'].append(str(world / side))
    proof['state'] = 'pruned'
    marker.write_text(json.dumps(proof, indent=2) + '\n')
    return proof
