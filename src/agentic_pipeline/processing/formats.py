"""Format contracts and bounded input discovery."""
from __future__ import annotations
import hashlib
import os
from pathlib import Path
from ..contracts import ConfigError, PipelineError, BudgetError
from ..security import safe_path, open_input

FORMATS={'csv','tsv','json','jsonl','txt','md','html','sqlite','directory','xml','inline','artifact','docx','xlsx'}
OUTPUTS=FORMATS-{'directory','xml','inline','artifact','docx','xlsx'}
def format_of(path,cfg):
    return cfg.get('format','directory' if path.is_dir() else path.suffix.lstrip('.').lower())

def hash_file(path,root=None):
    with (open_input(root,path) if root is not None else path.open('rb')) as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

# Directory input is a bounded, explicit list, not an unrestricted walk.
def input_files(root,cfg,limits):
    import fnmatch
    if cfg.get('format') in ('inline','artifact'):
        return []
    path=safe_path(root,cfg['path'])
    fmt=format_of(path,cfg)
    if fmt!='directory':
        if not path.is_file() or path.stat().st_size>limits.max_bytes:
            raise PipelineError('Missing or oversized input')
        return [path]
    if not path.is_dir():
        raise ConfigError('Directory input required')
    patterns=cfg.get('include',[])
    recursive=cfg.get('recursive',False)
    if not isinstance(patterns,list) or not patterns or any(not isinstance(x,str) or '/' in x or '\\' in x for x in patterns) or type(recursive) is not bool:
        raise ConfigError('Directory requires explicit filename patterns')
    result=[]
    size=0
    visited=0
    for folder,dirs,files in os.walk(path,followlinks=False):
        dirs[:]=[d for d in dirs if not d.startswith('.') and not (Path(folder)/d).is_symlink() and d not in ('output','venv','node_modules','__pycache__') ] if recursive else []
        visited+=len(dirs)+len(files)+1
        if visited>20000:
            raise BudgetError('Directory traversal limit')
        for name in sorted(files):
            if name.startswith('.') or not any(fnmatch.fnmatchcase(name,pat) for pat in patterns):
                continue
            candidate=safe_path(root,(Path(folder)/name).relative_to(root).as_posix())
            if format_of(candidate,{}) not in FORMATS-{'directory','inline','artifact'}:
                continue
            size+=candidate.stat().st_size
            result.append(candidate)
            if size>limits.max_bytes or len(result)>1000:
                raise BudgetError('Directory input budget')
    return sorted(result)
