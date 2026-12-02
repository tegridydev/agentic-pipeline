"""Shared workspace configuration and definition loading."""
from __future__ import annotations
from .contracts import load_json, load_definition
from .security import safe_path

def models(root):
    p = safe_path(root, 'models.json')
    return load_json(p) if p.exists() else {}

def definition(root, path):
    return load_definition(safe_path(root, path))

def doctor(root):
    from .setup import health
    return health(root)
