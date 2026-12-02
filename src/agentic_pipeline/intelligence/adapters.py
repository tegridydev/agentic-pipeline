"""Explicit local preparation helpers. No network, dynamic imports or source execution."""
from ..durability import publish_new
from ..validation_primitives import word_tokens
from collections import defaultdict
import ast
import hashlib
import json
from pathlib import Path
import re
import unicodedata
from ..contracts import canonical, parse_json
from ..security import safe_path, open_input
from ..schemas import validate
from .catalog import SPECS
from .contracts import require, obj, ID, text
from .campaigns import rows, MAX_CAMPAIGN_CASES


def write_rows(root, destination, records):
    """Publish a new JSONL file after full validation; remove partial output on failure."""
    import os
    from tempfile import NamedTemporaryFile
    root=Path(root).resolve(); path=safe_path(root,destination,write=True)
    require(not path.exists(),'Output already exists')
    path.parent.mkdir(parents=True,exist_ok=True)
    count=0; total=0; temp=None
    try:
        with NamedTemporaryFile(mode='wb',dir=path.parent,prefix='.intelligence-',delete=False) as stream:
            temp=Path(stream.name)
            for record in records:
                encoded=(canonical(record)+'\n').encode('utf-8');count+=1;total+=len(encoded)
                require(count<=MAX_CAMPAIGN_CASES and total<=128*1024**2,'Preparation output limit exceeded')
                stream.write(encoded)
            require(count>0,'No eligible records')
            stream.flush();os.fsync(stream.fileno())
        # Exclusive publication: hard-link the temporary file, then unlink it.
        # Workspace directory is trusted; no overwriting or implicit replacement.
        publish_new(temp,path)
    finally:
        if temp is not None: temp.unlink(missing_ok=True)
    return {'records':count,'bytes':total,'output':destination}


def case_id(*parts):
    return hashlib.sha256(canonical(list(parts)).encode()).hexdigest()


def checked(kind,record):
    validate(record,SPECS[kind].input_schema)
    return record


def localisation_records(source,locale,context='',glossary=''):
    """Flat JSON object of resource key -> text only; nested formats are separate adapters."""
    from .domains.language import validate_syntax
    path=Path(source).absolute()
    with open_input(path.parent,safe_path(path.parent,path.name)) as stream: raw=stream.read(16*1024**2+1)
    require(len(raw)<=16*1024**2,'Resource file too large')
    data=parse_json(raw.decode('utf-8'));require(isinstance(data,dict),'Resource must be a flat JSON object')
    for key,value in data.items():
        require(isinstance(value,str),'Resource values must be strings');validate_syntax(value)
        yield checked('multilingual-localisation',dict(case_id=case_id(locale,key,value,context,glossary),resource_key=key,locale=locale,segment=value,context=context,glossary=glossary))


def source_records(root,folder,kind,*,max_files=10000):
    """Static Python-only source inventory, one packet per top-level definition or bounded chunk.

    The selected directory is trusted and explicitly chosen; never import modules.
    A rejected oversized, unsafe or syntactically invalid Python file aborts preparation.
    """
    require(kind in ('repository-intelligence','technical-documentation-factory'),'Unsupported source index mode')
    root=Path(root).resolve();directory=safe_path(root,folder);require(directory.is_dir(),'Source directory required')
    count=0
    import os
    for parent,dirs,files in os.walk(directory,followlinks=False):
        # Avoid generated or private trees; refuse links rather than traverse them.
        dirs[:]=sorted(d for d in dirs if not d.startswith('.') and d not in ('node_modules','__pycache__','venv','dist','build','output'))
        for name in sorted(files):
            if not name.endswith('.py') or name.startswith('.'):continue
            path=Path(parent)/name;relative=path.relative_to(root).as_posix();safe_path(root,relative)
            count+=1;require(count<=max_files,'Source file limit exceeded')
            with open_input(root,path) as stream: raw=stream.read(512*1024+1)
            require(len(raw)<=512*1024,'Python source exceeds 512 KiB')
            code=raw.decode('utf-8');tree=ast.parse(code,filename='source.py');lines=code.splitlines(keepends=True)
            if kind=='technical-documentation-factory':
                definitions=[n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef))]
                for n in definitions:
                    start=min([n.lineno]+[d.lineno for d in n.decorator_list]);end=n.end_lineno
                    excerpt=''.join(lines[start-1:end]);require(len(excerpt)<=6000,'Definition exceeds packet size; supply a prepared excerpt')
                    yield checked(kind,dict(case_id=case_id(relative,start,end,excerpt),path=relative,symbol=n.name,excerpt=excerpt,audience='Software developers'))
            else:
                # Keep line boundaries and provide explicit line ranges for later verification.
                chunk=[];size=0;start=1
                for index,line in enumerate(lines,1):
                    require(len(line)<=6000,'Source line exceeds packet size')
                    if size+len(line)>6000:
                        excerpt=''.join(chunk)
                        yield checked(kind,dict(case_id=case_id(relative,start,index-1,excerpt),path=relative,excerpt=excerpt,context=f'Lines {start}-{index-1}; static source only'))
                        chunk=[];size=0;start=index
                    chunk.append(line);size+=len(line)
                if chunk:
                    excerpt=''.join(chunk)
                    yield checked(kind,dict(case_id=case_id(relative,start,len(lines),excerpt),path=relative,excerpt=excerpt,context=f'Lines {start}-{len(lines)}; static source only'))


def _normal(value):
    return ' '.join(word_tokens(unicodedata.normalize('NFKC',value).casefold()))


ENTITY_INPUT=obj(record_id=ID,name=text(200),authority_id=text(160,0),description=text(3000))


def entity_candidates(source,*,max_records=20000,max_block=50):
    """Bounded candidate blocking by normalised name and supplied authority identifier.

    Not fuzzy entity matching; oversize blocks fail rather than silently dropping pairs.
    The first implementation is bounded in memory and deliberately not a million-row index.
    """
    records={};blocks=defaultdict(list);pairs=set()
    for row in rows(source):
        validate(row,ENTITY_INPUT);key=row['record_id'];require(key not in records,'Duplicate entity record ID')
        require(len(records)<max_records,'Entity preparation record limit exceeded')
        records[key]=row
        keys=[('name',_normal(row['name']))]
        if row['authority_id']:keys.append(('authority',row['authority_id']))
        for block in keys:
            require(block[1],'Empty entity blocking key');blocks[block].append(key)
            require(len(blocks[block])<=max_block,'Oversized entity block; refine source selection')
    for block in sorted(blocks):
        ids=sorted(blocks[block])
        for i,left in enumerate(ids):
            for right in ids[i+1:]:
                pair=(left,right)
                if pair in pairs:continue
                require(len(pairs)<MAX_CAMPAIGN_CASES,'Candidate pair limit exceeded');pairs.add(pair)
                a,b=records[left],records[right]
                yield checked('universal-entity-resolution',dict(case_id=case_id(left,right),left_id=left,right_id=right,left_record=canonical(a),right_record=canonical(b),left_authority_id=a['authority_id'],right_authority_id=b['authority_id']))


def document_records(root, folder, kind, *, max_files=10000):
    """Read bounded text/Markdown files into archive or graph evidence packets."""
    import os
    require(kind in ('digital-archive-intelligence','knowledge-graph-construction'),'Unsupported document preparation mode')
    root=Path(root).resolve();directory=safe_path(root,folder);require(directory.is_dir(),'Document directory required')
    count=0
    for parent,dirs,files in os.walk(directory,followlinks=False):
        dirs[:]=sorted(d for d in dirs if not d.startswith('.') and d not in ('node_modules','__pycache__','venv','dist','build','output'))
        for name in sorted(files):
            if name.startswith('.') or Path(name).suffix.lower() not in ('.txt','.md'):continue
            path=Path(parent)/name;relative=path.relative_to(root).as_posix();safe_path(root,relative)
            count+=1;require(count<=max_files,'Document file limit exceeded')
            with open_input(root,path) as stream:raw=stream.read(512*1024+1)
            require(len(raw)<=512*1024,'Document exceeds 512 KiB')
            content=raw.decode('utf-8');document_id=case_id(relative,hashlib.sha256(raw).hexdigest())
            # Non-overlapping bounded passages; no automatic cross-boundary inference.
            for start in range(0,len(content),6000):
                passage=content[start:start+6000]
                if not passage.strip():continue
                row=dict(case_id=case_id(document_id,start),document_id=document_id,passage=passage)
                if kind=='digital-archive-intelligence':row['original_path']=relative
                yield checked(kind,row)
