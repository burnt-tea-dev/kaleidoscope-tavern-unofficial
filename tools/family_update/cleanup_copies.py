"""Delete retired deployment copies; current configuration and references stay protected."""
import argparse
import fcntl
import os
from pathlib import Path
import stat

from family_update import common as c
from family_update import retention


MAINTENANCE_ROOT = Path('/root/senluo-maintenance')


def absolute_paths(value):
    if isinstance(value, dict):
        for key, child in value.items():
            # The scan boundary and recorded command arguments are metadata.
            # CI argv paths are not local evidence; explicit report/source refs are.
            if key not in {'retention_root', 'backup_roots', 'command', 'test_command'}:
                yield from absolute_paths(child)
    elif isinstance(value, list):
        for child in value:
            yield from absolute_paths(child)
    elif isinstance(value, str) and value.startswith('/') and '\n' not in value:
        yield Path(value)


def cleanup_context(track=None):
    """Read the maintenance roots and protect the paths named directly in them."""
    def present(path, *, document=False):
        if track:
            return track(path, document=document) is not None
        try:
            path.stat()
        except FileNotFoundError:
            return False
        return True

    def read(path, *, optional=False):
        if optional and not present(path, document=True):
            return {}
        if track:
            track(path, document=True)
        value = c.read(path)
        if track:
            track(path, document=True)
        return value

    current = read(c.CONFIG_PATH)
    if current != c.CONFIG:
        raise RuntimeError('Cleanup configuration changed; plan again')
    policy = read(c.Q / 'senluo-policy.json')
    upstream = read(c.T / 'family/upstream.lock.json')
    lease = read(c.LEASE, optional=True)
    selector_path = MAINTENANCE_ROOT / 'config/current.json'
    selector = read(selector_path, optional=True)
    declared_backup_state = policy.get('world_backup_state')
    backup_state = Path(declared_backup_state or MAINTENANCE_ROOT / 'world-backup.json')
    backups = read(backup_state, optional=True)
    reviews = [read(Path(current[key]), optional=True)
               for key in ('extension_validation', 'preserved_reconciliation', 'preserved_additions',
                           'identity_migration', 'container_recovery_plan', 'translation_reconciliation')
               if current.get(key)]

    protected = {c.R, c.B, c.W, c.Q, *c.SOURCES.values(), c.CONFIG_PATH}
    if c.EXTENSION:
        protected.add(c.EXTENSION)
    paths = set(absolute_paths([current, policy, upstream, lease, selector, backups, *reviews]))
    missing = {path for path in paths if not present(path)}
    references = paths - missing
    references.update(path for path in (selector_path, backup_state) if present(path))

    # An output can be a child of the active run, such as its deployment directory.
    runs = Path(current['retention_root']) / 'runs'
    active_outputs = [Path(output) for output in (lease.get('candidate'), selector.get('output_dir')) if output]
    for path in active_outputs:
        if path.is_relative_to(runs) and path != runs:
            run = runs / path.relative_to(runs).parts[0]
            if present(run):
                references.add(run)

    # A prepared release that is not installed yet has no installation record.
    # Its local declaration is already a reference above; a wrong one must not
    # silently leave that release unprotected.
    for path in map(Path, current.get('retained_runs', [])):
        if path.parent != runs or path not in references:
            raise ValueError('retained_runs must name an existing run directory: ' + str(path))

    references.update(path.resolve() for path in tuple(references))
    backup_configured = declared_backup_state or backup_state in references
    recovery_points = backups.get('current', [])
    # Without the current selector the live run is unknown, so nothing is retired.
    recovery_ready = bool(selector.get('output_dir')) and all(output in references for output in active_outputs) and (
        not backup_configured or bool(recovery_points) and
        all(Path(point[key]) in references for point in recovery_points for key in ('backup', 'receipt'))
    )
    return {'protected': sorted(protected), 'references': sorted(references), 'lease': c.LEASE,
            'missing_references': sorted(missing), 'recovery_ready': recovery_ready,
            'world_backup_state': str(backup_state) if backup_configured else None}


def context_path_identity(paths, documents=()):
    """Track namespaces and full stat for parsed maintenance documents."""
    paths, documents = set(map(Path, paths)), set(map(Path, documents))
    resolved = {path: path.resolve() for path in paths | documents}
    pending = set(resolved) | set(resolved.values())
    identities = {}
    while pending:
        path = pending.pop()
        for node in [path, *path.parents]:
            if node in identities:
                continue
            try:
                info = node.lstat()
            except FileNotFoundError:
                identities[node] = None
                continue
            link = os.readlink(node) if stat.S_ISLNK(info.st_mode) else None
            # A running protected world may append data or create children.
            # Its unchanged namespace still protects the same subtree.
            identities[node] = (info.st_dev, info.st_ino, info.st_mode,
                                (link, info.st_mtime_ns, info.st_ctime_ns) if link is not None else None)
            if link is not None:
                target = Path(link)
                pending.add(target if target.is_absolute() else node.parent / target)
    contents = {}
    for path in documents:
        try:
            info = resolved[path].lstat()
        except FileNotFoundError:
            contents[path] = None
            continue
        contents[path] = (info.st_dev, info.st_ino, info.st_mode, info.st_size,
                          info.st_mtime_ns, info.st_ctime_ns)
    return {'resolved': resolved, 'identities': identities, 'documents': contents}


def execution_context_provider():
    """Reuse parsed context only within this cleanup; recheck all path identities."""
    cached = expected = None
    def reader():
        nonlocal cached, expected
        if cached is None:
            expected = {'resolved': {}, 'identities': {}, 'documents': {}}
            def track(path, document=False):
                snapshot = context_path_identity([path], [path] if document else [])
                for group, values in snapshot.items():
                    for key, value in values.items():
                        if key in expected[group] and expected[group][key] != value:
                            raise RuntimeError('Cleanup context paths changed while reading; plan again')
                        expected[group][key] = value
                if document:
                    return snapshot['documents'][path]
                return snapshot['identities'][snapshot['resolved'][path]]
            value = cleanup_context(track)
            for path in [*value['protected'], *value['references']]:
                track(path)
            # Never bind old parsed JSON to metadata collected after it changed.
            if context_path_identity(expected['resolved'], expected['documents']) != expected:
                raise RuntimeError('Cleanup context paths changed while reading; plan again')
            cached = value
        elif context_path_identity(expected['resolved'], expected['documents']) != expected:
            raise RuntimeError('Cleanup context paths changed; plan again')
        return cached
    return lambda: execution_context(reader)


def execution_context(reader=None):
    expected = c.CONFIG.get('retention_pid_namespace')
    if not isinstance(expected, str) or not expected.startswith('pid:[') or not expected.endswith(']'):
        raise ValueError('Set retention_pid_namespace from the actual host /proc/1/ns/pid before deletion')
    if os.readlink('/proc/self/ns/pid') != expected:
        raise RuntimeError('Cleanup is outside the configured host process namespace; cannot prove copies are idle')
    return (reader or cleanup_context)()


def perform(*, execute=False, retire_outputs=None):
    root = c.CONFIG.get('retention_root')
    if not root:
        raise ValueError('Set retention_root explicitly before cleanup-copies')
    provider = execution_context_provider() if execute else cleanup_context
    context = provider()
    planned = retention.plan(Path(root), retire_outputs=retire_outputs, **context)
    if not execute:
        if retire_outputs is not None or any(row.get('kind') == 'run_intermediates' and row['delete']
                                            for row in planned['outputs']):
            return {**planned, 'read_only_summary_not_executable_plan': True,
                    'outputs': retention.reviewed_output_summaries(planned['outputs'])}
        return planned
    result = retention.execute(planned, **context, context=provider)
    c.R.mkdir(parents=True, exist_ok=True)
    c.atomic(c.R / 'retention-cleanup.json', result)
    if result.get('state') != 'completed':
        raise RuntimeError('Cleanup is partial; inspect ' + str(c.R / 'retention-cleanup.json'))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--retire-outputs', type=Path)
    args = parser.parse_args(argv)
    if not args.execute:
        return perform(retire_outputs=args.retire_outputs)
    # The same lock and visible lease exclude deployment while cleanup runs.
    with c.LOCK.open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        c.lease_available()
        return perform(execute=True, retire_outputs=args.retire_outputs)


def after_deployment():
    if not c.CONFIG.get('retention_root'):
        return
    try:
        main(['--execute'])
    except Exception as error:
        warning = {'cleanup_failed': True, 'error': str(error), 'live_deployment_unchanged': True, 'recorded_at': c.now()}
        try:
            c.atomic(c.R / 'retention-cleanup-warning.json', warning)
        except OSError:
            pass
        print('RETIRED_COPY_CLEANUP_PENDING: ' + str(error), flush=True)
