"""Regenerate the ten tracked native workflow examples from their source contracts."""
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
from agentic_pipeline.intelligence.catalog import SPECS,definition

if __name__=='__main__':
    for kind,spec in SPECS.items():
        source=ROOT/'examples/datasets'/f'{kind}.jsonl'
        graph=ROOT/'examples/pipelines'/f'{kind}.json'
        source.write_text(json.dumps(spec.sample,ensure_ascii=False)+'\n',encoding='utf-8')
        graph.write_text(json.dumps(definition(kind,f'examples/datasets/{kind}.jsonl',f'output/{kind}.jsonl'),indent=2)+'\n',encoding='utf-8')
