"""Compatibility entry point for established advanced workflow definitions."""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from agentic_pipeline.template_library.advanced import KINDS, MAX_CASES, SOURCES, SCHEMAS, PROMPTS, definition, text, obj, enum, ID, SOURCE

if __name__=='__main__':
    root=Path(__file__).resolve().parents[1]
    for kind in KINDS:
        path=root/'pipelines'/f'{kind}.json'
        path.write_text(json.dumps(definition(kind,f'examples/datasets/{kind}.jsonl',f'output/{kind}.jsonl'),indent=2)+'\n',encoding='utf-8')
