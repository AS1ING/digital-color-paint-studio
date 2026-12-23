"""Run regression scripts in isolated processes, with factory settings."""
import argparse,os,subprocess,tempfile
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--blender',default='blender')
p.add_argument('--edition',choices=('local-ai','standalone','both'),default='both')
a=p.parse_args()
root=Path(__file__).resolve().parents[1]
(root/'tmp').mkdir(exist_ok=True)
for edition in ('local-ai','standalone') if a.edition=='both' else (a.edition,):
 with tempfile.TemporaryDirectory(prefix='dcps-blender-') as folder:
  env=os.environ.copy()
  env['DCPS_EDITION']=edition
  env['DCPS_SRC']=str(root/('src' if edition=='local-ai' else 'standalone'))
  for key in ('BLENDER_USER_CONFIG','BLENDER_USER_SCRIPTS','BLENDER_USER_EXTENSIONS'):
   env[key]=str(Path(folder)/key)
   Path(env[key]).mkdir()
  for test in sorted((root/'tests').glob('check*.py')):
   print(f'Running {edition}: {test.name}',flush=True)
   subprocess.run([a.blender,'-b','-t','4','--factory-startup','--python-exit-code','1','--python',str(test)],cwd=root,env=env,check=True)
print('All test scripts passed')
