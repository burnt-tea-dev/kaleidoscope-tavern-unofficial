"""Fixed organization transfer applies to current reads, never old evidence."""
import io
import sys
from pathlib import Path
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from family_update import current_author_validation as current
from family_update import workflow,cookery_cache_validation,github_reads


class TransferArtifacts(unittest.TestCase):
    def artifact(self, change=None):
        remote=current.current_name(current.REPOSITORY)
        names=['source.json','source.log']
        out=io.BytesIO()
        with zipfile.ZipFile(out,'w') as archive:
            for name in names:archive.writestr(name,b'Synthetic unchanged artifact bytes')
        raw=out.getvalue();prefix='repos/'+remote
        record={'id':current.REPOSITORY_ID,'full_name':remote}
        metadata={**record,'private':True,'owner':{'login':'burnt-tea-dev','id':344456559,'type':'Organization'}}
        artifact_name='current-author-functional'
        responses={prefix:metadata,prefix+'/actions/runs/7':{'repository':record,'status':'completed','conclusion':'success','head_sha':'source','head_branch':'main','event':'push','path':'.github/workflows/canonical.yml'},
            prefix+'/git/commits/source':{'tree':{'sha':'full-tree'}},prefix+'/actions/artifacts/8':{'name':artifact_name,'expired':False,'workflow_run':{'id':7,'head_sha':'source'},'digest':'sha256:'+current.digest(raw)}}
        if change:change(responses,prefix)
        current.artifact_members.cache_clear()
        try:
            with patch.object(workflow,'gh_json',side_effect=lambda endpoint:responses[endpoint]),patch.object(cookery_cache_validation,'private_ci_records',return_value=(['canonical'],[],[])),patch.object(github_reads,'api_bytes',return_value=raw):
                return current.artifact_members(7,8,'source','full-tree')
        finally:current.artifact_members.cache_clear()

    def test_readers_use_exact_same_id_current_private_organization(self):
        members,ci=self.artifact();self.assertTrue(members);self.assertEqual(ci['artifact_id'],8)
        self.assertEqual(current.REPOSITORY,'casama233/senluo-family-integration-private')

    def test_wrong_id_owner_visibility_and_run_record_are_rejected(self):
        mutations=[lambda rows,p:rows[p].update(id=1),lambda rows,p:rows[p].update(private=False),
            lambda rows,p:rows[p]['owner'].update(id=1),lambda rows,p:rows[p]['owner'].update(type='User'),
            lambda rows,p:rows[p].update(full_name='foreign/senluo-family-integration-private'),
            lambda rows,p:rows[p+'/actions/runs/7']['repository'].update(id=1),
            lambda rows,p:rows[p+'/actions/runs/7']['repository'].update(full_name='foreign/senluo-family-integration-private')]
        for index,mutate in enumerate(mutations):
            with self.subTest(case=index),self.assertRaises(AssertionError):self.artifact(mutate)


if __name__=='__main__':unittest.main()
