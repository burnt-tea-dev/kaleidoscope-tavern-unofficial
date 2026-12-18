"""Direct deletion counterexamples; temp fixtures only, no native/live operations."""
import copy
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from family_update import retention as m, storage

class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.lease = self.root / 'lease.json'
        self.a, self.b, self.c = [self.deployment(name, day, saved_only=day == 3)
                                for name, day in [('old', 1), ('previous', 2), ('new', 3)]]
        self.write(self.lease, {'state': 'completed', 'candidate': str(self.c)})
        self.idle = patch.object(m, 'assert_idle')
        self.idle.start()
        self.addCleanup(self.idle.stop)
    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
    def modify(self, output, name, fn):
        p = output / name
        d = json.loads(p.read_text())
        fn(d)
        self.write(p, d)
    def deployment(self, name, day, saved_only=False):
        r = self.root / name
        stamp = f'2026-10-{day:02}T01:00:00+00:00'
        assembled, reviewed, engine = name + '-assembled', name + '-reviewed', 'original-engine'
        refs = [{'path': str(r / relative), 'sha256': relative + '-existing-digest'} for relative in [
            'saved-world-report.json', 'exact-engine/native-report.json', 'production-before/backup-receipt.json',
            'build-evidence.json', 'static-evidence.json']]
        packs = [{'side': side, 'uuid': side + '-uuid', 'files': {'manifest.json': hashlib.sha256(b'copy').hexdigest()}} for side in ['behavior', 'resource']]
        inventory = {'packs': [{**p, 'files': {'manifest.json': hashlib.sha256(b'old pack').hexdigest()}, 'path': str(self.root / 'live' / (p['side'] + '_packs') / p['uuid'])} for p in packs]}
        rollback = {'backup': str(r / 'production-snapshot'), 'original_inventory': str(r / 'production-before/inventory.json'),
                    'retired': [[str(r / 'production-rollback' / (p['side'] + '_packs') / p['uuid']), p['path']] for p in inventory['packs']]}
        backup_files = {path: hashlib.sha256(b'backup').hexdigest() for path in ['level.dat', 'db/data', 'behavior_packs/behavior-uuid/manifest.json', 'resource_packs/resource-uuid/manifest.json']}
        dep = {'state': 'deployed_running', 'completed_at': stamp, 'guard_admission_passed': True,
               'receipt_sha256': reviewed, 'assembled_receipt_sha256': assembled, 'poststart_report': str(r / 'poststart-verification.json'),
               'rollback': str(r / 'production-rollback'), 'versions': {'family': [day]}}
        post = {'ok': True, 'summary': {'status': 'RUNNING'}, 'receipt_sha256': reviewed, 'pack_count': 2,
                'exact_pack_files_and_order': True, 'whole_stack_quality': True, 'native_started': True,
                'family_initialized': True, 'errors': [], 'drift': {'ok': True}, 'versions': dep['versions']}
        native = {'candidate_receipt_sha256': assembled, 'bds': True, 'exact_files_checked': True,
                  'test_only_overlays': [], 'simulated_players': False, 'real_players': 0, 'engine_sha256': engine,
                  'engine_inputs': {'original': 'bound'}, 'versions': dep['versions'],
                  'runs': [{'phase': phase, 'started': True, 'family_initialized': True, 'exit_code': 0,
                            'errors': [], 'real_player_connections': 0, 'ok': True} for phase in ['first', 'restart']]}
        saved = {**native, 'fresh_stopped_backup': True, 'existing_world_loaded': True, 'saved_world_migration': True,
                 'players': 0, 'player_records_before': {'player': 'existing'}, 'player_records_after': {'player': 'existing'},
                 'snapshot_source': str(r / 'production-snapshot'), 'snapshot_cutoff': stamp,
                 'backup_receipt': next(p for p in refs if p['path'].endswith('backup-receipt.json')),
                 'runs': [{**run, 'player_records_unchanged': True, 'custom_container_inventories_retained': True} for run in native['runs']]}
        docs = {'deployment-result.json': dep, 'poststart-verification.json': post, 'saved-world-report.json': saved,
                'exact-engine/native-report.json': native, 'admission-report.json': {'ok': True, 'candidate_receipt_sha256': assembled, 'reviewed_receipt_sha256': reviewed, 'complete_packs': 2},
                'production-before/backup-receipt.json': {'status': 'consistent_stopped_backup', 'live_status': 'STOPPED', 'consistent_stopped_snapshot': str(r / 'production-snapshot'), 'recorded_at': stamp, 'level_dat_sha256': backup_files['level.dat'], 'files': backup_files},
                'reviewed-family-receipt.json': {'acceptance': {'static': True, 'bds': True, 'saved_world_migration': True}, 'packs': packs,
                                               'assembled_receipt': {'path': str(r / 'release-candidate/family-receipt.json'), 'sha256': assembled}, 'evidence': {'reports': refs}},
                'build-evidence.json': {'candidate_receipt_sha256': assembled, 'versions': dep['versions'], 'sources': {'tavern': {'canonical_path': str(self.root / 'source')}}},
                'static-evidence.json': {'ok': True, 'pr_checks_verified': True, 'candidate_receipt_sha256': assembled},
                'rollback-map.json': rollback, 'production-before/inventory.json': inventory}
        if saved_only:
            saved.update(native_acceptance_source='saved_world')
            del docs['exact-engine/native-report.json']
            refs[:] = [row for row in refs if not row['path'].endswith('exact-engine/native-report.json')]
        for relative, value in docs.items():
            self.write(r / relative, value)
        for relative in m.COPIES:
            p = r / relative
            p.mkdir(parents=True)
            if relative.endswith('packs'):
                side = 'behavior' if relative.endswith('behavior_packs') else 'resource'
                (p / (side + '-uuid')).mkdir()
                (p / (side + '-uuid') / 'manifest.json').write_text('copy')
            else:
                (p / 'data').write_text('qa db')
        for relative in backup_files:
            p = r / 'production-snapshot' / relative
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text('backup')
        for source, _ in rollback['retired']:
            p = Path(source)
            p.mkdir(parents=True)
            (p / 'manifest.json').write_text('old pack')
        (r / 'production-staged/behavior_packs').mkdir(parents=True)
        (r / 'production-original-db').mkdir()
        (r / 'production-original-db/never').write_text('migration original')
        (r / 'original.mcaddon').write_text('author archive')
        (r / 'production-startup.log').write_text('evidence')
        return r
    def plan(self, **kwargs):
        return m.plan(self.root, lease=self.lease, **kwargs)
    def row(self, plan, output):
        return next(row for row in plan['outputs'] if row['output'] == str(output))
    def execute(self, planned, **kwargs):
        return m.execute(planned, lease=self.lease, **kwargs)
    def test_legacy_generated_copy_retirement_preserves_backups_and_active_output(self):
        before = {rel: (self.a / rel).read_bytes() for rel in m.REPORTS}
        p = self.plan()
        self.assertTrue(p['rollback_retention_ready'])
        self.assertEqual(len(self.row(p, self.a)['delete']), len(m.COPIES))
        self.assertTrue((self.a / 'production-snapshot').exists()) # read-only plan
        result = self.execute(p)
        self.assertEqual(result['state'], 'completed')
        for rel in m.COPIES:
            self.assertFalse((self.a / rel).exists())
            self.assertFalse((self.b / rel).exists())
            self.assertTrue((self.c / rel).exists())
        for rel, data in before.items():
            self.assertEqual((self.a / rel).read_bytes(), data)
        self.assertTrue((self.a / 'production-original-db/never').exists())
        self.assertTrue((self.a / 'original.mcaddon').exists())
        marker = json.loads((self.a / m.MARKER).read_text())
        self.assertTrue(marker['cannot_resume_or_redeploy'])
        self.assertEqual(marker['state'], 'pruned')
        for output in (self.a, self.b, self.c):
            self.assertTrue(all((output / rel).exists() for rel in m.BACKUPS))
        self.assertFalse((self.c / 'exact-engine/native-report.json').exists())
        self.assertIn('disk_after', result)
    def test_report_changed_after_header_discovery_is_still_validated_and_preserved(self):
        original_proof = m._proof
        calls = Counter()
        def changed_report(output, *args):
            calls[output] += 1
            if output == self.a:
                self.modify(self.a, 'poststart-verification.json', lambda d: d.update(receipt_sha256='changed-after-headers'))
            return original_proof(output, *args)
        with patch.object(m, '_proof', side_effect=changed_report):
            planned = self.plan()
        self.assertEqual(calls, Counter({self.a: 1, self.b: 1}))
        self.assertEqual(self.row(planned, self.a)['delete'], [])
        self.assertIn('Reviewed receipt binding differs', self.row(planned, self.a)['reason'])
        self.assertTrue((self.a / m.COPIES[0]).exists())
        self.assertTrue(self.row(planned, self.b)['delete'])
        self.assertTrue(planned['rollback_retention_ready'])
    def reviewed_plan(self, targets):
        receipt = json.loads((self.a / 'reviewed-family-receipt.json').read_text())
        self.write(self.a / 'release-candidate/family-receipt.json', {'packs': receipt['packs']})
        manifest = self.root / 'reviewed.json'
        self.write(manifest, {'schema': 1, 'outputs': [
            {'output': str(self.a), 'reason': 'Superseded test fixture; preserve original reports', 'targets': targets}]})
        return self.plan(retire_outputs=manifest)
    def stable_projection(self, reviewed_input=None):
        run = self.a
        source = {'owner': 'owned', 'repository': 'burnt-tea-dev/kaleidoscope-tavern-unofficial',
                  'commit': 'a' * 40, 'working_candidate': False}
        if reviewed_input:
            source = {'owner': 'preserved', 'role': 'curated_retained_input', 'kind': 'literal'}
        receipt_packs, lock_packs, order, projected = [], [], {'behavior': [], 'resource': []}, []
        for side, uid in [('behavior', '11111111-1111-4111-8111-111111111111'),
                          ('resource', '22222222-2222-4222-8222-222222222222')]:
            files = {'manifest.json': (side + ' manifest').encode(), 'scripts/main.js': (side + ' js').encode(),
                     'assets/reclaim.bin': (side.encode() * (512 * 1024))}
            pack_files = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
            world = 'Fixture World'
            relative = f'worlds/{world}/{side}_packs/{uid}'
            pack_root = run / 'lock-source-projection' / relative
            candidate_pack = run / 'release-candidate' / f'{side}_packs' / uid
            pack_root.mkdir(parents=True)
            candidate_pack.mkdir(parents=True)
            for name, data in files.items():
                candidate_file = candidate_pack / name
                candidate_file.parent.mkdir(parents=True, exist_ok=True)
                candidate_file.write_bytes(data)
                projection_file = pack_root / name
                projection_file.parent.mkdir(parents=True, exist_ok=True)
                os.link(candidate_file, projection_file)
            digest = hashlib.sha256(b'senluo-pack-tree-v1\0')
            for name in sorted(files):
                encoded = name.encode()
                digest.update(len(encoded).to_bytes(8, 'big'))
                digest.update(encoded)
                digest.update(len(files[name]).to_bytes(8, 'big'))
                digest.update(files[name])
            receipt_packs.append({'uuid': uid, 'side': side, 'version': [1, 2, 3], 'source': source,
                                  'dependencies': [], 'files': pack_files})
            lock_packs.append({'kind': side, 'uuid': uid, 'version': [1, 2, 3], 'path': relative,
                               'sha256': digest.hexdigest(), 'source':
                               ('third-party: reviewed-input sha256:' +
                                (hashlib.sha256(json.dumps(pack_files, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
                                 if reviewed_input == 'valid' else '0' * 64))
                               if reviewed_input else source['repository'] + '@' + source['commit']})
            order[side].append(uid)
            projected.extend(pack_root.rglob('*'))
        for side in ('behavior', 'resource'):
            (run / 'lock-source-projection/worlds' / 'Fixture World' / f'world_{side}_packs.json').write_text(
                json.dumps([{'pack_id': uid, 'version': [1, 2, 3]} for uid in order[side]]))
        lock = {'schema': 1, 'digest_format': 'senluo-pack-tree-v1', 'name': 'stable',
                'packs': lock_packs}
        self.write(run / 'family-lock.json', lock)
        raw = {'schema': 1, 'lock_sha256': hashlib.sha256((run / 'family-lock.json').read_bytes()).hexdigest(),
               'packs': receipt_packs, 'order': order}
        receipt_path = run / 'release-candidate/family-receipt.json'
        self.write(receipt_path, raw)
        build = json.loads((run / 'build-evidence.json').read_text())
        build['candidate_receipt_sha256'] = hashlib.sha256(receipt_path.read_bytes()).hexdigest()
        self.write(run / 'build-evidence.json', build)
        self.write(run / 'candidate-result.json', {
            'schema': 1, 'state': 'candidate_built_ci_verified',
            'candidate_receipt_sha256': hashlib.sha256(receipt_path.read_bytes()).hexdigest(),
            'family_lock_sha256': hashlib.sha256((run / 'family-lock.json').read_bytes()).hexdigest()})
        return run / 'lock-source-projection', run / 'release-candidate/behavior_packs/11111111-1111-4111-8111-111111111111/manifest.json'
    def reviewed_projection_plan(self, *guards, targets=None):
        output = self.a
        manifest = self.root / 'reviewed-projection.json'
        self.write(manifest, {'schema': 1, 'outputs': [{'output': str(output),
            'reason': 'Superseded stable lock projection; source-bound build retained',
            'targets': targets or ['release-candidate/behavior_packs', 'release-candidate/resource_packs',
                                   'lock-source-projection']} ]})
        return m.plan(self.root, lease=self.lease, protected=guards, retire_outputs=manifest)
    def test_stable_projection_retirement_frees_last_hardlink_alias(self):
        projection, candidate_file = self.stable_projection()
        old_marker = self.a / m.EXPLICIT_MARKER
        old_marker.write_text(json.dumps({'schema': 1, 'state': 'pruned',
            'targets': ['release-candidate/behavior_packs', 'release-candidate/resource_packs'],
            'retired_scopes': ['release-candidate/behavior_packs', 'release-candidate/resource_packs'],
            'removed': ['release-candidate/behavior_packs/older-reviewed-leaf']}))
        old_marker_bytes = old_marker.read_bytes()
        unknown = projection / 'review-note.txt'
        unknown.write_text('preserve')
        projection_file = projection / 'worlds/Fixture World/behavior_packs/11111111-1111-4111-8111-111111111111/manifest.json'
        self.assertEqual(candidate_file.stat().st_ino, projection_file.stat().st_ino)
        self.assertEqual(candidate_file.stat().st_nlink, 2)
        free_before = shutil.disk_usage(self.root).free
        result = self.execute(self.reviewed_projection_plan())
        self.assertEqual(result['state'], 'completed', result['errors'])
        self.assertGreater(shutil.disk_usage(self.root).free, free_before)
        self.assertFalse(candidate_file.exists())
        self.assertFalse(projection_file.exists())
        self.assertEqual(unknown.read_text(), 'preserve')
        self.assertTrue((self.a / 'family-lock.json').exists())
        self.assertTrue((self.a / 'build-evidence.json').exists())
        self.assertEqual(old_marker.read_bytes(), old_marker_bytes)
        self.assertTrue((self.a / 'lock-source-projection-retirement.json').is_file())
    def test_reviewed_owner_input_projection_retires_only_receipt_bound_files(self):
        projection, candidate_file = self.stable_projection(reviewed_input='valid')
        result = self.execute(self.reviewed_projection_plan(targets=['lock-source-projection']))
        self.assertEqual(result['state'], 'completed', result['errors'])
        self.assertTrue(candidate_file.exists())
        self.assertTrue((self.a / 'family-lock.json').exists())
        self.assertFalse(list(projection.rglob('manifest.json')))

    def test_reviewed_owner_input_projection_rejects_a_forged_source_digest(self):
        projection, candidate_file = self.stable_projection(reviewed_input='forged')
        with self.assertRaisesRegex(ValueError, 'reviewed-input label differs'):
            self.reviewed_projection_plan(targets=['lock-source-projection'])
        self.assertTrue(candidate_file.exists())
        self.assertTrue(list(projection.rglob('manifest.json')))

    def test_projection_only_retirement_keeps_existing_retirement_record(self):
        projection, _ = self.stable_projection()
        old_marker = self.a / m.EXPLICIT_MARKER
        old_marker.write_text(json.dumps({'schema': 1, 'state': 'pruned',
            'targets': ['release-candidate/behavior_packs', 'release-candidate/resource_packs'],
            'retired_scopes': ['release-candidate/behavior_packs', 'release-candidate/resource_packs'],
            'removed': ['release-candidate/behavior_packs/older-reviewed-leaf']}))
        old_marker_bytes = old_marker.read_bytes()
        result = self.execute(self.reviewed_projection_plan(targets=['lock-source-projection']))
        self.assertEqual(result['state'], 'completed', result['errors'])
        self.assertEqual(old_marker.read_bytes(), old_marker_bytes)
        self.assertTrue((self.a / 'lock-source-projection-retirement.json').is_file())
        self.assertTrue((self.a / 'release-candidate/behavior_packs/11111111-1111-4111-8111-111111111111/manifest.json').exists())
        self.assertFalse((projection / 'worlds/Fixture World/behavior_packs/11111111-1111-4111-8111-111111111111/manifest.json').exists())
    def test_stable_projection_refuses_current_reference_active_lease_and_unreviewed_file(self):
        projection, _ = self.stable_projection()
        candidate_file = self.a / 'release-candidate/behavior_packs/11111111-1111-4111-8111-111111111111/manifest.json'
        with self.assertRaisesRegex(ValueError, 'Current source/evidence/configuration reference'):
            self.reviewed_projection_plan(candidate_file)
        self.write(self.lease, {'state': 'active'})
        with self.assertRaisesRegex(ValueError, 'Active maintenance lease'):
            self.reviewed_projection_plan()
        self.write(self.lease, {'state': 'completed'})
        (projection / 'worlds/Fixture World/behavior_packs/11111111-1111-4111-8111-111111111111/unreviewed.txt').write_text('extra')
        with self.assertRaisesRegex(ValueError, 'file set differs'):
            self.reviewed_projection_plan()
    def test_stable_projection_refuses_wrong_file_hash_and_git_entry(self):
        projection, _ = self.stable_projection()
        pack = projection / 'worlds/Fixture World/resource_packs/22222222-2222-4222-8222-222222222222'
        (pack / 'scripts/main.js').write_text('changed')
        with self.assertRaisesRegex(ValueError, 'file hash differs'):
            self.reviewed_projection_plan()
        (pack / 'scripts/main.js').write_text('resource js')
        (projection / '.git').mkdir()
        with self.assertRaisesRegex(ValueError, 'Git entry'):
            self.reviewed_projection_plan()
    def test_stable_projection_refuses_selector_order_drift(self):
        projection, _ = self.stable_projection()
        selector = projection / 'worlds/Fixture World/world_behavior_packs.json'
        selector.write_text('[]')
        with self.assertRaisesRegex(ValueError, 'selector differs'):
            self.reviewed_projection_plan()
    def test_explicit_empty_directory_scope_is_bound_and_resumes_after_partial_cleanup(self):
        empty = self.a / 'production-rollback'
        shutil.rmtree(empty)
        for side in ['behavior_packs', 'resource_packs']:
            (empty / side).mkdir(parents=True)
        planned = self.reviewed_plan(['production-snapshot', 'production-rollback'])
        row = self.row(planned, self.a)
        self.assertEqual([target['relative'] for target in row['delete']], ['production-snapshot', 'production-rollback'])
        self.assertEqual(row['delete'][1]['metadata']['selected_files'], [])
        from family_update import cleanup_engine_inputs
        original_unlink = cleanup_engine_inputs.unlink_selected
        def interrupted(metadata, *args):
            if metadata['path'] == str(empty):
                raise RuntimeError('interrupted before empty scope completion')
            return original_unlink(metadata, *args)
        with patch.object(cleanup_engine_inputs, 'unlink_selected', side_effect=interrupted):
            partial = self.execute(planned)
        self.assertEqual(partial['state'], 'partial')
        marker = json.loads((self.a / m.EXPLICIT_MARKER).read_text())
        self.assertEqual(marker['retired_scopes'], ['production-snapshot'])
        self.assertEqual(marker['state'], 'partial')
        # Both scopes now contain only directories. A fresh plan must still
        # bind them and let the original partial marker close without a delete.
        resumed = self.execute(self.plan(retire_outputs=self.root / 'reviewed.json'))
        self.assertEqual(resumed['state'], 'completed', resumed['errors'])
        self.assertEqual(resumed['deleted'], [])
        marker = json.loads((self.a / m.EXPLICIT_MARKER).read_text())
        self.assertEqual(marker['state'], 'pruned')
        self.assertEqual(marker['retired_scopes'], ['production-snapshot', 'production-rollback'])
        self.assertTrue((empty / 'behavior_packs').is_dir())
        self.assertTrue((self.c / 'production-snapshot/db/data').exists())
        closed_marker = (self.a / m.EXPLICIT_MARKER).read_bytes()
        closed = self.plan(retire_outputs=self.root / 'reviewed.json')
        self.assertEqual(self.row(closed, self.a)['state'], 'no_remaining_copies')
        self.assertEqual(self.row(closed, self.a)['delete'], [])
        self.assertEqual(self.execute(closed)['state'], 'completed')
        self.assertEqual((self.a / m.EXPLICIT_MARKER).read_bytes(), closed_marker)
    def test_explicit_unselected_scope_preserves_diagnostics_and_closes_with_no_unlinks(self):
        relative = 'exact-engine/worlds/Family QA/db'
        diagnostic = self.a / relative / 'LOG'
        diagnostic.write_text('original diagnostic')
        planned = self.reviewed_plan([relative])
        self.assertEqual(self.row(planned, self.a)['delete'][0]['metadata']['selected_files'], [])
        result = self.execute(planned)
        self.assertEqual(result['state'], 'completed', result['errors'])
        self.assertEqual(result['deleted'], [])
        self.assertEqual(diagnostic.read_text(), 'original diagnostic')
        self.assertEqual((diagnostic.parent / 'data').read_text(), 'qa db')
        self.assertEqual(json.loads((self.a / m.EXPLICIT_MARKER).read_text())['retired_scopes'], [relative])
    def assert_unselected_scope_leaf_race(self, relative, leaf):
        planned = self.reviewed_plan([relative])
        self.assertEqual(self.row(planned, self.a)['delete'][0]['metadata']['selected_files'], [])
        added = self.a / relative / leaf
        calls = 0
        def context():
            nonlocal calls
            calls += 1
            if calls == 2:
                added.write_text('unplanned selected leaf')
            return {'lease': self.lease}
        result = self.execute(planned, context=context)
        self.assertEqual(result['state'], 'partial')
        self.assertIn('Selected generated files changed', result['errors'][0]['error'])
        self.assertEqual(result['deleted'], [])
        self.assertEqual(added.read_text(), 'unplanned selected leaf')
    def test_empty_scope_gaining_selected_leaf_rejects_at_execution_boundary(self):
        self.assert_unselected_scope_leaf_race('production-staged', 'new-copy.bin')
    def test_unselected_scope_gaining_selected_database_leaf_rejects_at_execution_boundary(self):
        self.assert_unselected_scope_leaf_race('exact-engine/worlds/Family QA/db', '000002.ldb')
    def test_failed_partial_and_metadata_mismatch_preserved(self):
        for file, edit in [('deployment-result.json', lambda d: d.update(state='rolled_back_before_restart')),
                           ('poststart-verification.json', lambda d: d.update(ok=False)),
                           ('saved-world-report.json', lambda d: d.update(candidate_receipt_sha256='other')),
                           ('admission-report.json', lambda d: d.update(reviewed_receipt_sha256='other')),
                           ('production-before/backup-receipt.json', lambda d: d.update(live_status='RUNNING'))]:
            with self.subTest(file=file):
                p = self.a / file
                original = p.read_text()
                self.modify(self.a, file, edit)
                self.assertEqual(self.row(self.plan(), self.a)['delete'], [])
                p.write_text(original)
        (self.a / 'exact-engine/native-report.json').unlink()
        self.assertEqual(self.row(self.plan(), self.a)['delete'], [])
    def test_current_references_preserve_output(self):
        p = self.plan(protected=[self.c, self.a / 'reviewed-family-receipt.json'])
        self.assertEqual(self.row(p, self.a)['delete'], [])
    def test_source_sibling_does_not_hide_deployment(self):
        protected = self.root / 'source-sibling'
        protected.mkdir()
        self.assertTrue(self.row(self.plan(protected=[protected]), self.a)['delete'])
    def test_active_process_and_active_lease_preserve_all(self):
        with patch.object(m, 'assert_idle', side_effect=RuntimeError('active process')):
            self.assertEqual(self.row(self.plan(), self.a)['delete'], [])
        self.write(self.lease, {'state': 'active', 'candidate': str(self.c)})
        self.assertEqual(self.row(self.plan(), self.a)['delete'], [])
    def test_symlink_special_git_and_source_overlap_preserved(self):
        path = self.a / m.COPIES[0] / 'unsafe'
        for mode in ['symlink', 'fifo', 'git']:
            with self.subTest(mode=mode):
                if mode == 'symlink':
                    path.symlink_to(self.root / 'source')
                elif mode == 'fifo':
                    os.mkfifo(path)
                else:
                    path = path.with_name('.git')
                    path.write_text('source checkout')
                self.assertEqual(self.row(self.plan(), self.a)['delete'], [])
                path.unlink()
                path = path.with_name('unsafe')
        self.modify(self.a, 'build-evidence.json', lambda d: d.update(sources={'tavern': {'canonical_path': str(self.a / m.COPIES[0])}}))
        self.assertEqual(self.row(self.plan(), self.a)['delete'], [])
    def test_child_mount_does_not_block_root_but_target_mount_preserved(self):
        historical = self.root / 'historical-mount'
        historical.mkdir()
        with patch.object(m, '_mount_paths', return_value={historical}):
            self.assertTrue(self.row(self.plan(), self.a)['delete'])
        nested = self.a / m.COPIES[0] / 'mounted'
        nested.mkdir()
        with patch.object(m, '_mount_paths', return_value={nested}):
            self.assertEqual(self.row(self.plan(), self.a)['delete'], [])
        with patch.object(m, '_mount_paths', return_value={self.root, historical}):
            self.assertTrue(self.row(self.plan(), self.a)['delete'])
            with self.assertRaisesRegex(ValueError, 'Mounted'):
                m._safe_path(historical / 'run', self.root, m._mount_paths())
    def test_bind_mounted_names_share_process_and_reference_guards(self):
        other = Path('/other-name')
        table = [('8:1', Path('/'), Path('/')), ('8:2', Path('/data'), self.root), ('8:2', Path('/'), other)]
        alias = other / 'data' / self.a.relative_to(self.root)
        proc = self.root / 'fake-proc'
        (proc / '123456').mkdir(parents=True)
        with patch('family_update.storage.mount_table', return_value=table), \
                patch.object(m, 'mount_table', return_value=table):
            self.assertEqual(storage.mount_names(self.a), {self.a, alias})
            self.assertTrue(self.row(self.plan(proc_root=proc), self.a)['delete'])
            (proc / '123456/cmdline').write_bytes(b'server\0--world=' + str(alias / 'db').encode())
            self.assertEqual(self.row(self.plan(proc_root=proc), self.a)['delete'], [])
            (proc / '123456/cmdline').unlink()
            (proc / '123456/cwd').symlink_to(alias)
            with self.assertRaisesRegex(RuntimeError, 'active process'):
                storage.assert_idle(self.a, proc)
            (proc / '123456/cwd').unlink()
            self.assertEqual(self.row(self.plan(proc_root=proc, references=[alias]), self.a)['delete'], [])
    def test_plan_metadata_change_refuses_execution_without_marker(self):
        p = self.plan()
        self.modify(self.a, 'poststart-verification.json', lambda d: d.update(receipt_sha256='new'))
        with self.assertRaisesRegex(ValueError, 'plan changed'):
            self.execute(p)
        self.assertFalse((self.a / m.MARKER).exists())
    def test_lease_or_reference_added_after_plan_blocks_before_deletion(self):
        p = self.plan()
        self.write(self.lease, {'state': 'active', 'candidate': str(self.c)})
        with self.assertRaisesRegex(ValueError, 'lease became active'):
            self.execute(p)
        self.assertTrue((self.a / m.COPIES[0]).exists())
        self.write(self.lease, {'state': 'completed'})
        with self.assertRaisesRegex(ValueError, 'plan changed'):
            self.execute(p, context=lambda: {'protected': [self.a / 'reviewed-family-receipt.json']})
    def test_lease_becomes_active_during_cleanup_then_bound_plan_resumes(self):
        p = self.plan()
        calls = 0
        def context():
            nonlocal calls
            calls += 1
            if calls == 3:
                self.write(self.lease, {'state': 'active', 'candidate': str(self.c)})
            return {'lease': self.lease}
        result = self.execute(p, context=context)
        self.assertEqual(result['state'], 'partial')
        self.assertFalse((self.a / m.COPIES[0]).exists())
        self.assertTrue((self.a / m.COPIES[1]).exists())
        self.write(self.lease, {'state': 'completed'})
        resumed = self.execute(self.plan())
        self.assertEqual(resumed['state'], 'completed')
        self.assertEqual(json.loads((self.a / m.MARKER).read_text())['state'], 'pruned')
    def test_partial_rmtree_resume_and_report_binding_preserved(self):
        p = self.plan()
        real = shutil.rmtree
        calls = 0
        def interrupted(path):
            nonlocal calls
            calls += 1
            if calls == 2:
                next(Path(path).rglob('manifest.json')).unlink()
                raise OSError('interrupted after unlink')
            real(path)
        with patch.object(m.shutil, 'rmtree', side_effect=interrupted):
            result = self.execute(p)
        self.assertEqual(result['state'], 'partial')
        resumed = self.execute(self.plan())
        self.assertEqual(resumed['state'], 'completed')
        self.assertFalse((self.a / m.COPIES[1]).exists())
    def test_unknown_marker_and_nonempty_stage_do_not_delete(self):
        self.write(self.a / m.MARKER, {'state': 'partial', 'metadata_binding': {'foreign': True}})
        self.assertEqual(self.row(self.plan(), self.a)['delete'], [])
        (self.a / m.MARKER).unlink()
        (self.a / 'production-staged/foreign').write_text('unknown staged input')
        self.assertTrue(self.row(self.plan(), self.a)['delete'])
    def test_cmdline_reference_without_cwd_or_fd_preserves_output(self):
        proc = self.root / 'fake-proc'
        job = proc / '123456'
        job.mkdir(parents=True)
        (job / 'cmdline').write_bytes(b'python\0--config=' + str(self.a / 'config.json').encode() + b'\0')
        self.assertEqual(self.row(self.plan(proc_root=proc), self.a)['delete'], [])

    def test_newly_idle_output_is_deferred_without_blocking_original_safe_selection(self):
        older = self.deployment('older-active', 4)
        self.modify(older, 'deployment-result.json', lambda d: d.update(completed_at='2026-09-30T01:00:00+00:00'))
        real_idle = m._assert_idle
        def still_active(output, proc_root):
            if output == older:
                raise RuntimeError('active process')
            return real_idle(output, proc_root)
        with patch.object(m, '_assert_idle', side_effect=still_active):
            planned = self.plan()
        self.assertEqual(self.row(planned, older)['state'], 'preserved')
        result = self.execute(planned)
        self.assertEqual(result['state'], 'completed')
        self.assertEqual(result['newly_eligible_deferred'], [str(older)])
        self.assertFalse((self.a / m.COPIES[0]).exists())
        self.assertTrue((older / m.COPIES[0]).is_dir())
        self.assertFalse((older / m.MARKER).exists())
    def failed_pack_fixture(self):
        output = self.root / 'failed-test-delivery'
        candidate = self.root / 'kept-original/release-candidate'
        before = {name: {'name': name, 'status': status, 'version': 'fixture'}
                  for name, status in [('formal-fixture', 'STOPPED'), ('test-fixture', 'RUNNING')]}
        self.write(output / 'servers-before.json', before)
        self.write(output / 'release.json', {
            'test_delivery_completed': False, 'error': 'Original readiness failure', 'recovery_error': None,
            'shared_flock_released_on_exit': True, 'lease_unchanged': True, 'server_properties_unchanged': True,
            'formal': before['formal-fixture'], 'staging': before['test-fixture']})
        (output / 'runner.py').write_text('original diagnostic runner\n')
        (output / 'native.log').write_text('original failed log\n')
        receipt = {'schema': 1, 'lock_sha256': 'a' * 64, 'packs': [], 'order': {}}
        for side, uid in [('behavior', '11111111-1111-4111-8111-111111111111'),
                          ('resource', '22222222-2222-4222-8222-222222222222')]:
            pack = candidate / f'{side}_packs' / uid
            self.write(pack / 'manifest.json', {'header': {'uuid': uid, 'version': [1, 2, 3]}})
            (pack / 'payload.bin').write_bytes(b'duplicate asset')
            self.write(pack / 'model.json', {'original': side})
            files = {p.relative_to(pack).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                     for p in pack.rglob('*') if p.is_file()}
            receipt['packs'].append({'side': side, 'uuid': uid, 'version': [1, 2, 3], 'dependencies': [],
                'source': {'owner': 'preserved', 'official_author_release': False,
                           'role': 'curated_retained_input' if side == 'behavior' else 'owner_accepted_author_replacement'},
                'files': files})
            receipt['order'][side] = [uid]
            self.write(candidate / f'world_{side}_packs.json', [{'pack_id': uid, 'version': [1, 2, 3]}])
            shutil.copytree(pack, output / f'failed-{side}_packs' / uid)
        self.write(candidate / 'family-receipt.json', receipt)
        manifest = self.root / 'failed-retirements.json'
        self.write(manifest, {'schema': 1, 'outputs': [{'output': str(output),
            'reason': 'Ended readiness failure; original complete candidate is retained',
            'targets': list(m.FAILED_PACK_COPIES), 'retained_candidate': str(candidate)}]})
        return output, candidate, manifest

    def test_failed_pack_duplicates_use_existing_executor_and_keep_candidate_and_reports(self):
        output, candidate, manifest = self.failed_pack_fixture()
        original = {p: p.read_bytes() for base in (candidate, output) for p in base.rglob('*')
                    if p.is_file() and not any(part in m.FAILED_PACK_COPIES for part in p.parts)}
        self.assertFalse(any(row['output'] == str(output) for row in self.plan()['outputs']))
        planned = self.plan(retire_outputs=manifest)
        self.assertIn(str(candidate), planned['protected'])
        result = self.execute(planned)
        self.assertEqual(result['state'], 'completed', result['errors'])
        self.assertEqual(len(result['deleted']), 6)
        self.assertTrue(all(not any((output / rel).rglob('*.*')) for rel in m.FAILED_PACK_COPIES))
        self.assertTrue(all(path.read_bytes() == data for path, data in original.items()))
        self.assertFalse(json.loads((output / 'release.json').read_text())['test_delivery_completed'])

    def test_explicit_retirement_does_not_scan_unselected_historical_copies(self):
        output, candidate, manifest = self.failed_pack_fixture()
        untouched = {path: path.read_bytes() for base in (self.a, self.b) for path in base.rglob('*') if path.is_file()}
        with patch.object(m, '_proof', wraps=m._proof) as proofs, patch.object(m, '_walk', wraps=m._walk) as walks:
            planned = self.plan(retire_outputs=manifest)
            result = self.execute(planned)
        self.assertEqual(result['state'], 'completed', result['errors'])
        self.assertEqual(len(result['deleted']), 6)
        self.assertTrue(planned['rollback_retention_ready'])
        self.assertEqual({row['output'] for row in planned['outputs']}, {str(output)})
        self.assertTrue(all(path.read_bytes() == raw for path, raw in untouched.items()))
        self.assertTrue((candidate / 'family-receipt.json').is_file())
        self.assertFalse(any(call.args[0] in (self.a, self.b) for call in proofs.call_args_list))
        self.assertFalse(any(any(base in call.args[0].parents for base in (self.a, self.b)) for call in walks.call_args_list))

    def test_failed_pack_different_unknown_and_wrong_uuid_files_stay(self):
        output, candidate, manifest = self.failed_pack_fixture()
        bp, rp = [next((output / rel).iterdir()) for rel in m.FAILED_PACK_COPIES]
        (bp / 'payload.bin').write_bytes(b'different fixture')
        (bp / 'unknown.json').write_text('unique diagnostic')
        self.modify(rp, 'manifest.json', lambda d: d['header'].update(uuid='wrong-uuid'))
        result = self.execute(self.plan(retire_outputs=manifest))
        self.assertEqual(result['state'], 'completed', result['errors'])
        self.assertEqual({p.name for p in bp.iterdir()}, {'payload.bin', 'unknown.json'})
        self.assertEqual({p.name for p in rp.iterdir()}, {'manifest.json', 'model.json', 'payload.bin'})
        self.assertTrue((candidate / 'family-receipt.json').is_file())

    def test_failed_pack_recovery_and_complete_source_order_are_required(self):
        output, candidate, manifest = self.failed_pack_fixture()
        mutations = [
            (output / 'release.json', lambda d: d.update(recovery_error='recovery failed')),
            (output / 'release.json', lambda d: d['staging'].update(status='STOPPED')),
            (candidate / 'family-receipt.json', lambda d: d['packs'][0].pop('source')),
            (candidate / 'family-receipt.json', lambda d: d['packs'][0]['source'].update(role='unknown-role')),
            (candidate / 'world_behavior_packs.json', lambda d: d.clear()),
        ]
        for path, mutate in mutations:
            with self.subTest(path=path):
                original = path.read_bytes()
                data = json.loads(original)
                mutate(data)
                self.write(path, data)
                with self.assertRaises(ValueError):
                    self.plan(retire_outputs=manifest)
                path.write_bytes(original)
        next(candidate.rglob('payload.bin')).unlink()
        with self.assertRaisesRegex(ValueError, 'pack file set differs'):
            self.plan(retire_outputs=manifest)

    def test_failed_pack_kept_candidate_cannot_be_another_retirement_target(self):
        output, candidate, manifest = self.failed_pack_fixture()
        data = json.loads(manifest.read_text())
        data['outputs'].insert(0, {'output': str(candidate.parent), 'reason': 'Must stay protected',
                                  'targets': list(m.COPIES[:2])})
        self.write(manifest, data)
        with self.assertRaisesRegex(ValueError, 'Current source/evidence/configuration reference'):
            self.plan(retire_outputs=manifest)
        self.assertTrue(next(candidate.rglob('payload.bin')).exists())

    def test_failed_pack_candidate_change_before_execute_stops_without_unlinks(self):
        output, candidate, manifest = self.failed_pack_fixture()
        planned = self.plan(retire_outputs=manifest)
        next(candidate.rglob('payload.bin')).write_bytes(b'changed retained source')
        with self.assertRaisesRegex(ValueError, 'Retained candidate pack content differs'):
            self.execute(planned)
        self.assertFalse((output / m.EXPLICIT_MARKER).exists())
        self.assertEqual(len(list(output.rglob('payload.bin'))), 2)

    def test_failed_pack_partial_resume_after_own_manifest_unlink(self):
        from family_update import cleanup_engine_inputs as inputs
        output, candidate, manifest = self.failed_pack_fixture()
        unlink = inputs.unlink_selected
        def interrupted(metadata, root, ledger, record):
            def removed(path):
                record(path)
                if path.endswith('/manifest.json'):
                    raise OSError('fixture interrupted after actual unlink')
            unlink(metadata, root, ledger, removed)
        with patch.object(inputs, 'unlink_selected', side_effect=interrupted):
            first = self.execute(self.plan(retire_outputs=manifest))
        self.assertEqual(first['state'], 'partial')
        self.assertEqual(len(first['deleted']), 1)
        result = self.execute(self.plan(retire_outputs=manifest))
        self.assertEqual(result['state'], 'completed', result['errors'])
        self.assertEqual(len(result['deleted']), 5)
        self.assertEqual(len(list(candidate.rglob('manifest.json'))), 2)

    def test_root_must_be_explicit_absolute_and_not_symlink(self):
        with self.assertRaises(ValueError):
            m.plan(Path('relative'))
        alias = self.root / 'alias'
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            m.plan(alias)

if __name__ == '__main__':
    unittest.main()
