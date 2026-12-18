#!/usr/bin/env python3
"""Fail closed on a corrupted runtime, reused release identity or uncommitted build.

Two tiers (owner-approved simplification):

* Development runs ``check``: structural invariants only --
  UUIDs, versions, dependency locks, symlinks, untracked runtime files,
  append-only release history, repository identity and (with --archive) exact
  archive equality. Editing runtime no longer needs a version bump per commit.
* ``--release`` and ``--archive`` always enforce the frozen runtime identity and
  release history for the declared version. ``--identity`` requests the same
  identity check during development without requiring a clean commit.

freeze is an explicit maintainer operation. The receipt inventories every
exported file, never certifies client behaviour, and requires an identity check.
"""
from pathlib import Path
import argparse,hashlib,json,subprocess,sys,zipfile,os
ROOT=Path(__file__).resolve().parents[1]

def fail(message):raise SystemExit('BASELINE: '+message)
def read(path):return json.loads(path.read_text(encoding='utf-8-sig'))
def require_identity_for_receipt(receipt,identity):
 if receipt and not identity:fail('--receipt requires --identity, --release or --archive')
def fingerprint(root):
 rows={}
 for p in sorted(root.rglob('*')):
  if p.is_symlink():fail('symlink in runtime: '+str(p))
  if p.is_file():rows[p.relative_to(root).as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
 digest=hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(',',':')).encode()).hexdigest()
 return {'sha256':digest,'files':len(rows)},rows

# Tavern release tokens outside the manifests. Each must name exactly the
# current release once; the manifests are checked with the owned UUIDs below.
TAVERN_RELEASE_TOKENS={
 'runtime/BP/scripts/data/cookery-guide-payload.js':lambda version:'"version": '+json.dumps(version),
 'runtime/BP/scripts/data/build-version.js':lambda version:"BUILD_VERSION='"+version+"-baseline.1'",
}

def validate_release_projections(config):
 # Bind every authored Tavern release token before hashing or claiming an
 # identity; generic fixture packs keep their manifest-only contract.
 if config.get('repository')!='casama233/kaleidoscope-tavern-unofficial':return
 version=config['version'];current='.'.join(map(str,version))
 owned={pack['uuid'] for pack in config['packs'].values()}
 for side,relative in config['runtime'].items():
  name=relative+'/manifest.json'
  try:
   manifest=read(ROOT/name)
   versions=[manifest['header']['version'],*(m['version'] for m in manifest['modules']),
             *(d['version'] for d in manifest.get('dependencies',[]) if d.get('uuid') in owned)]
  except (OSError,KeyError,TypeError,ValueError) as error:fail('Tavern release version projection invalid: '+name+': '+str(error))
  if any(v!=version for v in versions):fail('Tavern release version projection invalid: '+name+': owned version differs from '+current)
 for name,token in TAVERN_RELEASE_TOKENS.items():
  try:count=(ROOT/name).read_text(encoding='utf-8').count(token(current))
  except OSError as error:fail('Tavern release version projection invalid: '+name+': '+str(error))
  if count!=1:fail('Tavern release version projection invalid: '+name+': expected one '+current+' token, found '+str(count))

def validate(config):
 if not isinstance(config.get('version'),list) or len(config['version'])!=3 or any(type(x) is not int or x<0 for x in config['version']):fail('invalid release version')
 for name in ['package.json','release.json']:
  path=ROOT/name
  if path.exists() and read(path).get('version')!='.'.join(map(str,config['version'])):fail(name+' version differs from release version')
 for name in ['README.md','README.zh-TW.md']:
  path=ROOT/name
  if path.exists():
   for line in path.read_text(encoding='utf-8').splitlines():
    for prefix in ['## Current maintained baseline: ','## 當前維護基線：']:
     if line.startswith(prefix) and line[len(prefix):]!='.'.join(map(str,config['version'])):fail(name+' maintained version differs from release version')
 validate_release_projections(config)
 manifests={};trees={};files={}
 for side,relative in config['runtime'].items():
  root=ROOT/relative;manifests[side]=m=read(root/'manifest.json')
  if m['header']['uuid']!=config['packs'][side]['uuid']:fail(side+' UUID changed')
  version=m['header']['version']
  if version!=config['version']:fail(side+' version differs from release version')
  if not all(x['version']==version for x in m['modules']):fail(side+' module versions differ')
  expected=config['packs'][side]['dependencies']
  if m.get('dependencies',[])!=expected:fail(side+' dependencies differ from reviewed lock')
  trees[side],files[side]=fingerprint(root)
 if len(set(p['uuid'] for p in config['packs'].values()))!=len(config['packs']):fail('duplicate own pack UUID')
 for side,m in manifests.items():
  for dep in m.get('dependencies',[]):
   for other in manifests.values():
    if dep.get('uuid')==other['header']['uuid'] and dep['version']!=other['header']['version']:fail('own BP/RP pair mismatch')
 return trees,files

def verify_export(config,archive,files):
 with zipfile.ZipFile(archive) as z:
  if len(z.namelist())!=len(set(z.namelist())):fail('duplicate archive entries')
  actual={n:hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist() if not n.endswith('/')}
  expected={side+'/'+p:h for side,rows in files.items() for p,h in rows.items()}
  # Both established layouts are supported; both are exact, with no extra files.
  grilling={('behavior_pack' if k.startswith('BP/') else 'resource_pack')+'/'+k.split('/',1)[1]:v for k,v in expected.items()}
  if actual!=expected and actual!=grilling:fail('archive differs from canonical runtime (missing, extra or patched file)')

def check(config,release=False,archive=None,history_base=None,identity=False):
 # Installable outputs cannot opt out of their version's reviewed bytes. Keep
 # this in the shared gate so family assembly and direct callers are covered.
 identity=identity or release or archive is not None
 if (ROOT/'.repo-target.json').exists():
  from family_update.repository_identity import target,verify_ci
  expected=target(config['repository']);metadata=read(ROOT/'.repo-target.json')
  if metadata.get('logical_runtime_repository')!=config['repository'] or expected['repository_id']!=config['repository_id']:fail('wrong logical repository mapping')
  if any(metadata.get(k)!=v for k,v in expected.items()):fail('wrong current repository target')
  try:verify_ci(config['repository'],os.environ)
  except (AssertionError,KeyError,OSError,ValueError) as error:fail('wrong repository identity: '+str(error))
 else:
  if os.getenv('GITHUB_REPOSITORY') and os.environ['GITHUB_REPOSITORY']!=config['repository']:fail('wrong repository')
  if os.getenv('GITHUB_REPOSITORY_ID') and int(os.environ['GITHUB_REPOSITORY_ID'])!=config['repository_id']:fail('wrong repository ID')
 trees,files=validate(config)
 if identity and trees!=config['source_trees']:fail('runtime changed without a reviewed version/hash update')
 history=read(ROOT/'release-history.json')
 if history_base and set(history_base)!={'0'}:
  valid=subprocess.run(['git','rev-parse','--verify',history_base+'^{commit}'],cwd=ROOT,capture_output=True)
  if valid.returncode:fail('history base is not a commit')
  previous=subprocess.run(['git','show',history_base+':release-history.json'],cwd=ROOT,capture_output=True,text=True)
  if previous.returncode==0:
   for key,value in json.loads(previous.stdout).items():
    if history.get(key)!=value:fail('historical release changed or removed: '+key)
 version='.'.join(map(str,config['version']))
 if identity and history.get(version)!=trees:fail('release identity differs from append-only release history')
 tracked=set(subprocess.check_output(['git','ls-files','-z'],cwd=ROOT).decode().split('\0'))
 for side,rows in files.items():
  for p in rows:
   if config['runtime'][side]+'/'+p not in tracked:fail('untracked runtime file: '+p)
 if release:
  status=subprocess.check_output(['git','status','--porcelain','--untracked-files=no'],cwd=ROOT,text=True)
  if status.strip():fail('commit reviewed changes before release packaging')
 if archive:verify_export(config,archive,files)
 return trees,files

def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('operation',choices=['check','freeze']);parser.add_argument('--release',action='store_true',help='require a clean commit and frozen release identity');parser.add_argument('--identity',action='store_true',help='require runtime == frozen baseline and release history (automatic with --release or --archive)');parser.add_argument('--history-base');parser.add_argument('--archive',type=Path);parser.add_argument('--receipt',type=Path);args=parser.parse_args()
 config=read(ROOT/'baseline.json')
 identity=args.identity or args.release or args.archive is not None
 require_identity_for_receipt(args.receipt,identity)
 if args.operation=='freeze':
  trees,_=validate(config);history_path=ROOT/'release-history.json';history=read(history_path) if history_path.exists() else {};version='.'.join(map(str,config['version']))
  if version in history and history[version]!=trees:fail('version already used; bump the release version')
  if version not in history and history and tuple(config['version'])<=max(tuple(map(int,v.split('.'))) for v in history):fail('release version must advance')
  from release_claim import claim_release,ReleaseClaimError
  try:claim_release(ROOT,config['version'],trees,config['repository'])
  except ReleaseClaimError as error:fail(str(error))
  history[version]=trees;config['source_trees']=trees
  history_path.write_text(json.dumps(history,indent=2)+'\n');(ROOT/'baseline.json').write_text(json.dumps(config,indent=2)+'\n')
  print('Frozen '+version);return
 trees,files=check(config,args.release,args.archive,args.history_base,identity)
 if args.receipt:
  payload={'schema':1,'repository':config['repository'],'source_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'version':config['version'],'source_trees':trees,'files':files,'archive_sha256':hashlib.sha256(args.archive.read_bytes()).hexdigest() if args.archive else None,'acceptance':{'static':True,'bds':False,'client':False}}
  args.receipt.parent.mkdir(parents=True,exist_ok=True);args.receipt.write_text(json.dumps(payload,indent=2)+'\n')
 label='Canonical baseline verified: ' if identity else 'Canonical structure verified (development; identity not checked): '
 print(label+'.'.join(map(str,config['version'])))
if __name__=='__main__':main()
