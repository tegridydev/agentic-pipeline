"""Inventory authored Python regex calls and JS/TS regex literals; no execution of source."""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import subprocess

METHODS = {'compile', 'match', 'fullmatch', 'search', 'split', 'findall', 'finditer', 'sub', 'subn'}
SKIP = {'__pycache__', 'node_modules', '.git', '.venv', '.pytest_cache', 'dist', 'build'}


def files(root, suffixes):
    for base in ('src', 'frontend', 'tools', 'benchmarks', 'tests', 'examples'):
        for path in sorted((root / base).rglob('*')):
            if path.suffix in suffixes and not SKIP.intersection(path.parts) and not path.is_relative_to(root / 'src/agentic_pipeline/web'):
                yield path


def python_patterns(root):
    result = []
    for path in files(root, {'.py'}):
        source = path.read_text(encoding='utf-8')
        tree = ast.parse(source)
        aliases = set()
        names = {}
        for item in ast.walk(tree):
            if isinstance(item, ast.Import):
                aliases.update(alias.asname or alias.name for alias in item.names if alias.name == 're')
            if isinstance(item, ast.ImportFrom) and item.module == 're':
                names.update({alias.asname or alias.name: alias.name for alias in item.names if alias.name in METHODS})
        for item in ast.walk(tree):
            if not isinstance(item, ast.Call):
                continue
            fn = item.func
            method = (fn.attr if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name) and fn.value.id in aliases else names.get(fn.id) if isinstance(fn, ast.Name) else None)
            if method not in METHODS:
                continue
            value = item.args[0] if item.args else next((keyword.value for keyword in item.keywords if keyword.arg == 'pattern'), None)
            result.append({'file': path.relative_to(root).as_posix(), 'line': item.lineno, 'method': method,
                           'pattern': value.value if isinstance(value, ast.Constant) and isinstance(value.value, str) else None,
                           'expression': ast.get_source_segment(source, value) if value else None})
    return sorted(result, key=lambda row: (row['file'], row['line']))


JS_SCAN = r'''
const fs = require('fs'), ts = require(process.argv[1]);
const files = JSON.parse(fs.readFileSync(0,'utf8'));
const out=[];
for(const name of files){
  const src=ts.createSourceFile(name,fs.readFileSync(name,'utf8'),ts.ScriptTarget.Latest,true);
  function visit(node){
    if(node.kind===ts.SyntaxKind.RegularExpressionLiteral || ((ts.isNewExpression(node)||ts.isCallExpression(node)) && node.expression.getText(src)==='RegExp')){
      out.push({file:name,line:src.getLineAndCharacterOfPosition(node.getStart(src)).line+1,expression:node.getText(src),method:node.kind===ts.SyntaxKind.RegularExpressionLiteral?'literal':'constructor'});
    }
    ts.forEachChild(node,visit);
  } visit(src);
}
process.stdout.write(JSON.stringify(out));
'''


def inventory(root, compiler=None):
    root = root.resolve()
    result = {'python': python_patterns(root), 'javascript': [], 'javascript_status': 'not_scanned'}
    if compiler:
        proc = subprocess.run(['node', '-e', JS_SCAN, compiler], input=json.dumps([str(path) for path in files(root, {'.ts', '.js', '.mjs'})]), capture_output=True, text=True, check=True, timeout=60)
        result['javascript'] = json.loads(proc.stdout)
        for row in result['javascript']:
            row['file'] = Path(row['file']).relative_to(root).as_posix()
        result['javascript_status'] = 'scanned'
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--typescript-compiler',help='Trusted installed TypeScript module path (optional)')
    args=parser.parse_args()
    print(json.dumps(inventory(args.root,args.typescript_compiler),indent=2))


if __name__=='__main__': main()
