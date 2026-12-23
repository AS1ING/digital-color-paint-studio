"""Build and validate independent local-AI and standalone install ZIPs."""
import argparse,hashlib,subprocess,tomllib,shutil,tempfile
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('--blender',default='blender')
p.add_argument('--edition',choices=('local-ai','standalone','both'),default='both')
a=p.parse_args()
root=Path(__file__).resolve().parents[1]
dist=root/'dist';dist.mkdir(exist_ok=True)
for edition in ('local-ai','standalone') if a.edition=='both' else (a.edition,):
 src=root/('src' if edition=='local-ai' else 'standalone')/'u1_color_audit'
 manifest=tomllib.loads((src/'blender_manifest.toml').read_text())
 with tempfile.TemporaryDirectory(prefix='dcps-build-') as td:
  temp=Path(td)
  clean=temp/'source'
  shutil.copytree(src,clean,ignore=shutil.ignore_patterns('__pycache__','*.pyc','.git'))
  subprocess.run([a.blender,'--command','extension','build','--source-dir',str(clean),'--output-dir',str(temp)],check=True)
  raw=temp/f"{manifest['id']}-{manifest['version']}.zip"
  name=f"DCPS_{manifest['version']}_{'SAM3' if edition=='local-ai' else 'Standalone'}.zip"
  archive=dist/name
  shutil.copyfile(raw,archive)
 subprocess.run([a.blender,'--command','extension','validate',str(archive)],check=True)
 digest=hashlib.sha256(archive.read_bytes()).hexdigest()
 (archive.with_suffix('.zip.sha256')).write_text(f'{digest}  {archive.name}\n')
 print(f'Validated: {archive.name} SHA-256 {digest}')
