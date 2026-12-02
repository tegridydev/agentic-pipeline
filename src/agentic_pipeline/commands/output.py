"""Stable command JSON output."""
import json

def dump(value):
    print(json.dumps(value, indent=2, ensure_ascii=True))
