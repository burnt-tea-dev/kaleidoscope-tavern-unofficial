"""Current reference changes and cleanup failures never modify live deployment."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from family_update import cleanup_copies as m


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.enterContext(patch.object(m, 'MAINTENANCE_ROOT', self.root / 'maintenance'))
        self.config_path = self.root / 'config.json'
        self.quality = self.root / 'quality'
        self.source = self.root / 'tavern'
        self.proof = self.root / 'private-validation.json'
        self.report = self.root / 'native-report.json'
        self.snapshot = self.root / 'old-deployment/production-snapshot'
        self.snapshot.mkdir(parents=True)
        config = {'retention_root': str(self.root / 'evidence'), 'extension_validation': str(self.proof), 'extension': str(self.root / 'private-source')}
        self.write(self.config_path, config)
        self.write(self.quality / 'senluo-policy.json', {'approved_receipt': str(self.root / 'live/reviewed-family-receipt.json')})
        self.write(self.root / 'live/reviewed-family-receipt.json', {})
        self.write(self.source / 'family/upstream.lock.json', {'source': str(self.root / 'private-source')})
        self.write(self.proof, {'world_source': str(self.snapshot)})
        self.write(self.report, {'world_source': str(self.snapshot)})
        self.write(m.MAINTENANCE_ROOT / 'config/current.json', {'output_dir': str(self.root / 'live')})
        self.patcher = patch.multiple(m.c, CONFIG=config, CONFIG_PATH=self.config_path, Q=self.quality, T=self.source, R=self.root / 'cleanup-output', B=self.root / 'bds', W=self.root / 'bds/worlds/Live', SOURCES={'tavern': self.source}, EXTENSION=self.root / 'private-source', LEASE=self.root / 'lease.json')
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def test_protects_whole_live_runs_and_direct_references_without_following_history(self):
        runs = Path(m.c.CONFIG['retention_root']) / 'runs'
        live, staging, old = (runs / name for name in ('live', 'staging', 'old'))
        receipt = live / 'deployment/receipt.json'
        evidence = old / 'source-batch.json'
        self.write(receipt, {'parent_source_batch': str(evidence)})
        self.write(evidence, {'output': str(old / 'unavailable-input.json')})
        (staging / 'deployment').mkdir(parents=True)
        self.write(m.c.LEASE, {'state': 'completed', 'candidate': str(staging / 'deployment')})
        self.write(m.MAINTENANCE_ROOT / 'config/current.json',
                   {'output_dir': str(receipt.parent), 'installed_receipt': str(receipt)})
        self.write(self.quality / 'senluo-policy.json', {'client_failure_reports': [{'report': str(self.report)}]})
        self.write(self.report, {'old_batch': str(evidence)})
        self.write(m.MAINTENANCE_ROOT / 'world-backup.json',
                   {'current': [{'backup': str(self.snapshot), 'receipt': str(receipt)}]})
        review_input = self.root / 'review-input.json'
        self.write(review_input, {})
        self.write(self.proof, {'input': str(review_input)})
        upstream_archive = self.root / 'upstream.zip'
        upstream_archive.touch()
        self.write(self.source / 'family/upstream.lock.json', {'archive': str(upstream_archive)})
        context = m.cleanup_context()
        for path in (live, staging, receipt, self.report, self.snapshot, review_input, upstream_archive):
            self.assertIn(path, context['references'])
        self.assertNotIn(evidence, context['references'])
        self.assertNotIn(old / 'unavailable-input.json', context['missing_references'])

    def test_retired_staging_pack_is_eligible_and_active_run_and_records_are_preserved(self):
        runs = Path(m.c.CONFIG['retention_root']) / 'runs'
        old = runs / 'old'
        active = runs / 'active'
        relative = Path('release-candidate/behavior_packs/cooked')
        old_pack, active_pack = old / relative, active / relative
        recent = old / 'batch-inputs/RecentlyEdited/BP'
        protected = old / 'pair/RP'
        for pack in (old_pack, active_pack, recent, protected):
            self.write(pack / 'manifest.json', {'header': {'uuid': 'fixture'}, 'modules': []})
            self.write(pack / 'blocks/block.json', {'format_version': '1.21.0'})
        internal_record = old_pack / 'logs/release.log'
        internal_record.parent.mkdir()
        internal_record.write_text('keep the deployment record')
        cutoff = old_pack.stat().st_mtime - 73 * 60 * 60
        for path in [old_pack, *old_pack.rglob('*'), active_pack, *active_pack.rglob('*'),
                     protected, *protected.rglob('*')]:
            os.utime(path, (cutoff, cutoff))
        record = old / 'release-candidate/family-receipt.json'
        self.write(record, {'pack': str(old_pack)})
        self.write(m.c.LEASE, {'state': 'completed', 'candidate': str(active)})
        self.write(self.quality / 'senluo-policy.json', {'retained_input': str(protected)})

        context = m.cleanup_context()
        with patch.object(m.retention, '_assert_idle'):
            planned = m.retention.plan(runs.parent, **context)
        self.assertTrue(planned['rollback_retention_ready'])
        self.assertEqual([row['path'] for output in planned['outputs'] for row in output['delete']],
                         [str(old_pack)])
        with patch.object(m.retention, '_assert_idle'):
            result = m.retention.execute(planned, **context)
        self.assertEqual(result['state'], 'completed', result['errors'])
        self.assertFalse((old_pack / 'manifest.json').exists())
        self.assertFalse((old_pack / 'blocks').exists())
        self.assertEqual(internal_record.read_text(), 'keep the deployment record')
        self.assertTrue(record.is_file())
        self.assertTrue((active_pack / 'manifest.json').is_file())
        self.assertTrue((recent / 'manifest.json').is_file())
        self.assertTrue((protected / 'manifest.json').is_file())
        self.assertIn('protected', next(r for r in planned['outputs'] if r['output'] == str(active))['reason'])

    def test_declared_unreleased_run_is_protected_whole_and_must_exist(self):
        runs = Path(m.c.CONFIG['retention_root']) / 'runs'
        pending = runs / 'pending'
        pack = pending / 'owner/batch-inputs/Pack/BP'
        self.write(pack / 'manifest.json', {'header': {'uuid': 'fixture'}, 'modules': []})
        old = pack.stat().st_mtime - 73 * 60 * 60
        for path in [pack, *pack.rglob('*')]:
            os.utime(path, (old, old))

        def planned():
            with patch.object(m.retention, '_assert_idle'):
                return m.retention.plan(runs.parent, **m.cleanup_context())['outputs']

        self.assertEqual([t['path'] for row in planned() for t in row['delete']], [str(pack)])
        for declared, accepted in (([str(pending)], True), ([str(runs / 'typo')], False), ([str(pack)], False)):
            config = {**m.c.CONFIG, 'retained_runs': declared}
            self.write(self.config_path, config)
            with self.subTest(declared=declared), patch.object(m.c, 'CONFIG', config):
                if accepted:
                    self.assertEqual([row['delete'] for row in planned()], [[]])
                else:
                    with self.assertRaisesRegex(ValueError, 'retained_runs'):
                        m.cleanup_context()

    def test_unknown_current_live_run_retires_nothing(self):
        self.assertTrue(m.cleanup_context()['recovery_ready'])
        (m.MAINTENANCE_ROOT / 'config/current.json').unlink()
        self.assertFalse(m.cleanup_context()['recovery_ready'])

    def test_historical_command_paths_do_not_hide_actual_report_dependencies(self):
        ci_report = self.root / 'former-ci-host/station-functional.json'
        ci_output = self.root / 'former-ci-host/runtime-functional.json'
        self.write(self.proof, {
            'world_source': str(self.snapshot),
            'test_command': ['python', '--output', str(ci_output)],
            'completed_checks': [{
                'command': ['node', '--report', str(ci_report)],
                'report': {'path': str(self.report)},
            }],
        })
        context = m.cleanup_context()
        refs = context['references']
        self.assertIn(self.report, refs)
        self.assertIn(self.snapshot, refs)
        self.assertNotIn(ci_report, refs)
        self.assertNotIn(ci_output, refs)
        self.assertNotIn(ci_report, context['missing_references'])
        self.assertNotIn(ci_output, context['missing_references'])

    def test_nested_update_configuration_omits_only_scan_boundary(self):
        nested = self.root / 'echoed-update-config.json'
        scan_root = Path(m.c.CONFIG['retention_root'])
        scan_root.mkdir()
        self.write(nested, {})
        self.write(self.proof, {'world_source': str(self.snapshot), 'update_config': str(nested),
                               'nested': {'retention_root': str(scan_root)}})
        refs = m.cleanup_context()['references']
        self.assertNotIn(scan_root, refs)
        for actual in [nested, self.proof, self.snapshot]:
            self.assertIn(actual, refs)

    def test_actual_archive_root_remains_a_dependency(self):
        scan_root = Path(m.c.CONFIG['retention_root'])
        scan_root.mkdir()
        self.write(self.proof, {'world_source': str(self.snapshot), 'archives': [str(scan_root)]})
        refs = m.cleanup_context()['references']
        self.assertIn(scan_root, refs)
        self.assertIn(self.snapshot, refs)

    def test_shared_backup_policy_passes_producer_index_and_protects_actual_world_not_scan_roots(self):
        state = self.root / 'world-backup.json'
        backup = self.root / 'backups/newest/world'
        receipt = self.root / 'backups/newest/receipt.json'
        original = self.root / 'bds/worlds/Live'
        backup.mkdir(parents=True)
        original.mkdir(parents=True)
        self.write(receipt, {'world': str(original), 'consistent_stopped_snapshot': str(backup)})
        self.write(state, {'backup_roots': [str(self.root / 'evidence')],
                           'protected_worlds': [str(original.parent)],
                           'current': [{'world': str(original), 'backup': str(backup), 'receipt': str(receipt)}]})
        self.write(self.quality / 'senluo-policy.json', {'world_backup_state': str(state)})
        context = m.cleanup_context()
        self.assertEqual(context['world_backup_state'], str(state))
        self.assertTrue(context['recovery_ready'])
        for path in [state, backup, receipt, original]:
            self.assertIn(path, context['references'])
        self.assertNotIn(self.root / 'evidence', context['references'])
        receipt.unlink()
        self.assertFalse(m.cleanup_context()['recovery_ready'])

    def test_policy_is_reread_before_each_boundary(self):
        first = m.cleanup_context()
        newer = self.root / 'new-live/reviewed-family-receipt.json'
        self.write(newer, {})
        self.write(self.quality / 'senluo-policy.json', {'approved_receipt': str(newer)})
        second = m.cleanup_context()
        self.assertNotEqual(first['references'], second['references'])
        self.assertIn(newer, second['references'])

    def test_changed_config_aborts(self):
        self.write(self.config_path, {**m.c.CONFIG, 'retention_root': str(self.root / 'different')})
        with self.assertRaisesRegex(RuntimeError, 'configuration changed'):
            m.cleanup_context()

    def test_missing_references_are_reported_and_invalidate_a_cached_context_if_restored(self):
        older = self.root / 'retired/older-report.json'
        pack = self.root / 'retired/pack'
        self.write(self.proof, {'reports': [str(self.report), str(older)], 'input': str(pack)})
        self.report.unlink()
        Path(m.c.CONFIG['retention_root']).mkdir()
        m.c.EXTENSION.mkdir()
        provider = self.context_provider()
        missing = sorted([self.report, older, pack])
        self.assertEqual(provider()['missing_references'], missing)
        self.assertEqual(m.perform()['missing_references'], list(map(str, missing)))
        self.write(self.report, {'world_source': str(self.snapshot)})
        with self.assertRaisesRegex(RuntimeError, 'context paths changed'):
            provider()

    def test_symlink_reference_also_protects_actual_snapshot(self):
        alias = self.root / 'snapshot-alias'
        alias.symlink_to(self.snapshot, target_is_directory=True)
        self.write(self.proof, {'world_source': str(alias)})
        refs = m.cleanup_context()['references']
        self.assertIn(alias, refs)
        self.assertIn(self.snapshot, refs)

    def test_failed_cleanup_and_warning_write_do_not_trigger_live_actions(self):
        with patch.object(m, 'main', side_effect=RuntimeError('active maintenance')), patch.object(m.c, 'atomic', side_effect=OSError('disk full')), patch.object(m.c, 'action') as live_action:
            m.after_deployment()
        live_action.assert_not_called()

    def test_execution_requires_real_host_process_namespace(self):
        with self.assertRaisesRegex(ValueError, 'retention_pid_namespace'):
            m.execution_context()
        with patch.dict(m.c.CONFIG, {'retention_pid_namespace': 'pid:[123]'}), patch.object(m.os, 'readlink', return_value='pid:[456]'):
            with self.assertRaisesRegex(RuntimeError, 'host process namespace'):
                m.execution_context()

    def test_partial_cleanup_persists_report_and_is_not_reported_as_success(self):
        with patch.object(m, 'execution_context', return_value={}), patch.object(m.retention, 'plan', return_value={}), patch.object(m.retention, 'execute', return_value={'state': 'partial', 'errors': ['changed backup']}), patch.object(m.c, 'atomic', side_effect=self.write):
            with self.assertRaisesRegex(RuntimeError, 'Cleanup is partial'):
                m.perform(execute=True)
        self.assertEqual(json.loads((m.c.R / 'retention-cleanup.json').read_text())['state'], 'partial')

    def context_provider(self):
        m.c.CONFIG['retention_pid_namespace'] = os.readlink('/proc/self/ns/pid')
        self.write(self.config_path, m.c.CONFIG)
        return m.execution_context_provider()

    def test_invocation_reuses_json_parsing_and_tolerates_protected_world_autosave(self):
        db = m.c.W / 'db'
        db.mkdir(parents=True)
        data = db / 'players.ldb'
        data.write_bytes(b'original live data')
        provider = self.context_provider()
        with patch.object(m.c, 'read', wraps=m.c.read) as reads:
            first = provider()
            parsed = reads.call_count
            data.write_bytes(data.read_bytes() + b'autosave append')
            (db / 'new-chunk.ldb').write_bytes(b'normal live chunk creation')
            self.assertEqual(provider(), first)
            self.assertEqual(reads.call_count, parsed)
        # A separate invocation parses again; this is not a permanent cache.
        with patch.object(m.c, 'read', wraps=m.c.read) as reads:
            m.execution_context_provider()()
            self.assertGreater(reads.call_count, 0)

    def test_root_json_same_size_rewrite_with_restored_mtime_invalidates_context(self):
        newer = self.root / 'new-deployment/production-snapshot'
        newer.mkdir(parents=True)
        provider = self.context_provider()
        provider()
        before = self.proof.stat()
        changed = self.proof.read_bytes().replace(b'old-deployment', b'new-deployment')
        self.assertEqual(len(changed), before.st_size)
        self.proof.write_bytes(changed)
        os.utime(self.proof, ns=(before.st_atime_ns, before.st_mtime_ns))
        with self.assertRaisesRegex(RuntimeError, 'context paths changed'):
            provider()

    def test_config_ctime_change_and_new_reference_are_never_reused(self):
        provider = self.context_provider()
        provider()
        before = self.config_path.stat()
        self.config_path.write_bytes(self.config_path.read_bytes())
        os.utime(self.config_path, ns=(before.st_atime_ns, before.st_mtime_ns))
        with self.assertRaisesRegex(RuntimeError, 'context paths changed'):
            provider()
        provider = m.execution_context_provider()
        provider()
        self.write(self.quality / 'senluo-policy.json', {'approved_receipt': str(self.root / 'different.json')})
        with self.assertRaisesRegex(RuntimeError, 'context paths changed'):
            provider()

    def test_live_reference_is_protected_and_changes_during_read_abort(self):
        self.assertIn(self.snapshot, self.context_provider()()['references'])
        original_read = m.c.read
        def raced_read(path):
            value = original_read(path)
            if Path(path) == self.proof:
                self.write(self.proof, {'world_source': str(self.root / 'new-snapshot')})
            return value
        with patch.object(m.c, 'read', side_effect=raced_read):
            with self.assertRaisesRegex(RuntimeError, 'changed while reading'):
                self.context_provider()()

    def test_non_json_reference_missing_to_present_and_symlink_retarget_abort_reuse(self):
        missing = self.root / 'future-snapshot'
        self.write(self.proof, {'world_source': str(missing)})
        provider = self.context_provider()
        provider()
        missing.mkdir()
        with self.assertRaisesRegex(RuntimeError, 'context paths changed'):
            provider()
        alias = self.root / 'snapshot-alias'
        alias.symlink_to(self.snapshot, target_is_directory=True)
        self.write(self.proof, {'world_source': str(alias)})
        provider = m.execution_context_provider()
        provider()
        alias.unlink()
        alias.symlink_to(missing, target_is_directory=True)
        with self.assertRaisesRegex(RuntimeError, 'context paths changed'):
            provider()

    def test_intermediate_symlink_replacement_is_detected_even_with_same_final_target(self):
        middle = self.root / 'indirect/link'
        middle.parent.mkdir()
        middle.symlink_to(self.snapshot, target_is_directory=True)
        alias = self.root / 'snapshot-alias'
        alias.symlink_to(middle, target_is_directory=True)
        self.write(self.proof, {'world_source': str(alias)})
        provider = self.context_provider()
        provider()
        original_alias = alias.lstat()
        middle.unlink()
        middle.symlink_to(self.snapshot, target_is_directory=True)
        self.assertEqual(alias.resolve(), self.snapshot)
        self.assertEqual(alias.lstat().st_ino, original_alias.st_ino)
        with self.assertRaisesRegex(RuntimeError, 'context paths changed'):
            provider()

    def test_cached_context_rejects_a_changed_lease_or_pid_namespace(self):
        self.write(m.c.LEASE, {'state': 'completed'})
        provider = self.context_provider()
        provider()
        self.write(m.c.LEASE, {'state': 'active', 'output': str(self.root / 'working')})
        with self.assertRaisesRegex(RuntimeError, 'context paths changed'):
            provider()
        with patch.object(m.os, 'readlink', return_value='pid:[different]'):
            with self.assertRaisesRegex(RuntimeError, 'host process namespace'):
                provider()


if __name__ == '__main__':
    unittest.main()
