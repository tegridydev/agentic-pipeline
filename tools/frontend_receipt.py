"""Explicitly refresh local asset hashes; this does not attest to compiler provenance."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from agentic_pipeline.asset_integrity import REQUIRED, check_assets


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--write',action='store_true');args=p.parse_args()
    assets=ROOT/'src/agentic_pipeline/web'; manifest=ROOT/'frontend/assets-manifest.json'
    if args.write:
        for name in REQUIRED:
            path=assets/name
            if not path.is_file() or path.is_symlink() or path.stat().st_size>16*1024**2:p.error('Invalid bundled asset: '+name)
        pin=json.loads((ROOT/'frontend/package.json').read_text())['devDependencies']['typescript']
        receipt={'schema_version':1,'compiler_reported':None,'reviewed_compiler':pin,'build_verified':False,'files':{name:hashlib.sha256((assets/name).read_bytes()).hexdigest() for name in sorted(REQUIRED)}}
        manifest.write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
    result=check_assets(assets);print(json.dumps(result,indent=2));return 0 if result['passed'] else 3

if __name__=='__main__':raise SystemExit(main())
