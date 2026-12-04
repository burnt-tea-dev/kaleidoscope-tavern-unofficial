#!/usr/bin/env python3
"""Prepare, resume and deploy one immutable full-family candidate.

The default is a read-only plan. --execute is required for every state change.
Local configuration provides paths and an existing BSM API adapter; credentials
and machine paths do not belong in the public repository.
"""
import argparse
import json
from pathlib import Path
import sys

# The sibling package and this entry script intentionally share the public
# command name; normal package import resolves its __init__.py first.
from family_update import common


def main(argv=None):
    if not __debug__:
        raise RuntimeError('Release safeguards require Python assertions; do not use -O/PYTHONOPTIMIZE')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('command', nargs='?', default='plan', choices=['plan', 'status', 'prepare', 'record-ci', 'deploy', 'update', 'staging-repair', 'saved-world', 'verify-live', 'recover-preinstall', 'cleanup-copies', 'cleanup-engine-inputs'])
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--retire-diagnostics', type=Path)
    parser.add_argument('--retire-outputs', type=Path)
    args = parser.parse_args(argv)
    if args.retire_diagnostics and args.command != 'cleanup-engine-inputs':
        parser.error('--retire-diagnostics is only valid for cleanup-engine-inputs')
    if args.retire_outputs and args.command != 'cleanup-copies':
        parser.error('--retire-outputs is only valid for cleanup-copies')
    common.configure(args.config)
    if args.command == 'staging-repair':
        if args.execute:
            common.verify_canonical_runner()
        from family_update import staging_repair
        result = staging_repair.run(execute=args.execute)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if 'staging_repair' in common.CONFIG:
        raise ValueError('A staging-repair configuration is only valid for the staging-repair command')
    if common.CONFIG.get('recovery_original_config') and args.command not in {'recover-preinstall', 'plan', 'status'}:
        raise ValueError('A recovery-only configuration cannot prepare or install a candidate')
    if args.execute and args.command not in {'plan', 'status'}:
        from family_update.memory_budget import require
        require(args.command)
    if args.command == 'recover-preinstall':
        if args.execute:
            common.verify_canonical_runner()
        from family_update import preinstall_recovery
        result = preinstall_recovery.main(['--execute'] if args.execute else [])
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.command in ['cleanup-copies', 'cleanup-engine-inputs']:
        if args.execute:
            common.verify_merged_runner()
        from family_update import cleanup_copies, cleanup_engine_inputs
        module = cleanup_copies if args.command == 'cleanup-copies' else cleanup_engine_inputs
        cleanup_args = ['--execute'] if args.execute else []
        if args.retire_diagnostics:
            cleanup_args += ['--retire-diagnostics', str(args.retire_diagnostics)]
        if args.retire_outputs:
            cleanup_args += ['--retire-outputs', str(args.retire_outputs)]
        result = module.main(cleanup_args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    from family_update import workflow
    if not args.execute or args.command in ['plan', 'status']:
        print(json.dumps(workflow.plan(), ensure_ascii=False, indent=2))
        return 0
    common.verify_canonical_runner(lease_bound=args.command in ['saved-world', 'verify-live'])
    if args.command == 'prepare':
        result = workflow.prepare()
    elif args.command == 'record-ci':
        result = workflow.record_static()
    elif args.command == 'deploy':
        result = workflow.deploy()
    elif args.command == 'update':
        from family_update.native_capacity_wait import wait_if_configured
        wait_if_configured()
        if (common.R / 'deployment-result.json').exists():
            result = workflow.verify_deployed()
        else:
            result = workflow.prepare()
            if result['state'] != 'no_runtime_changes':
                result = workflow.deploy()
    else:
        # These internal stages are lease-bound and are called only from the
        # stopped deployment process; standalone invocation cannot skip it.
        common.assert_lease()
        workflow.run_stage({'saved-world': 'rehearse_saved_world', 'verify-live': 'poststart_verify'}[args.command])
        result = {'stage': args.command, 'ok': True, 'client': False}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (AssertionError, RuntimeError, ValueError) as error:
        print('FAMILY UPDATE: ' + str(error), file=sys.stderr)
        raise SystemExit(1)
