"""Streaming record readers, transformations and safe output adapters."""
from __future__ import annotations
import asyncio,csv,html,os,sqlite3,tempfile,hashlib
from pathlib import Path
from .contracts import ConfigError,PipelineError,BudgetError,canonical,parse_json,fields
from .security import safe_path,csv_safe,open_input,defensive_sqlite
from .schemas import validate

FORMATS={'csv','tsv','json','jsonl','txt','md','html','sqlite','directory','xml','inline','artifact','docx','xlsx'}
OUTPUTS=FORMATS-{'directory','xml','inline','artifact','docx','xlsx'}
def format_of(path,cfg): return cfg.get('format','directory' if path.is_dir() else path.suffix.lstrip('.').lower())
async def ingest(ctx,cfg):
    if cfg.get('format')=='artifact':
        for row in ctx.store.records(ctx.store.descriptor(cfg['digest'],verify=False)): yield row
        return
    if cfg.get('format')=='inline':
        if 'text' in cfg:
            for line in cfg['text'].splitlines(): yield {'text':line}
        else:
            for row in cfg['records']: yield row
        return
    p=safe_path(ctx.root,cfg['path']); fmt=format_of(p,cfg)
    if fmt=='directory':
        for file in input_files(ctx.root,cfg,ctx.limits):
            rel=file.relative_to(ctx.root).as_posix()
            async for row in ingest(ctx,{'path':rel}): yield {'source':rel,'record':row}
        return
    if not p.is_file() or p.stat().st_size>ctx.limits.max_bytes: raise PipelineError('Missing or oversized input')
    if fmt=='sqlite':
        if any(p.with_name(p.name+suffix).exists() or p.with_name(p.name+suffix).is_symlink() for suffix in ('-wal','-shm','-journal')): raise PipelineError('SQLite source must be a closed, checkpointed snapshot')
        import re
        table=cfg.get('table','records')
        if not isinstance(table,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}',table): raise ConfigError('Invalid SQLite table')
        db=sqlite3.connect(p.as_uri()+'?mode=ro&immutable=1',uri=True); db.row_factory=sqlite3.Row
        try:
            defensive_sqlite(db,untrusted=True)
            if table.lower().startswith('sqlite_') or not any(r['schema']=='main' and r['name']==table and r['type']=='table' for r in db.execute('PRAGMA table_list')): raise PipelineError('Only ordinary user SQLite tables supported')
            if any(r['hidden']!=0 for r in db.execute('PRAGMA table_xinfo("'+table+'")')): raise PipelineError('Generated or hidden SQLite columns are not supported')
            db.set_authorizer(lambda action,a,b,schema,source: sqlite3.SQLITE_OK if (action==sqlite3.SQLITE_SELECT and source is None) or (action==sqlite3.SQLITE_READ and a==table and schema=='main' and source is None) else sqlite3.SQLITE_DENY)
            for row in db.execute('SELECT * FROM "'+table+'"'):
                value=dict(row)
                yield parse_json(value['json']) if set(value)=={'json'} and isinstance(value['json'],str) else value
        finally: db.close()
        return
    if fmt in ('docx','xlsx'):
        from .documents import read_documents
        with open_input(ctx.root,p) as f:
            for row in read_documents(f,fmt,ctx.limits.max_bytes): yield row
        return
    if fmt=='xml':
        # Expat never gets an external entity handler; reject all DTDs before expansion.
        from xml.parsers import expat
        parser=expat.ParserCreate(); depth=0; ready=[]; parts=[]; tag=None; attrs={}; chars=0
        def reject(*args): raise PipelineError('XML DTD/entity declarations prohibited')
        parser.StartDoctypeDeclHandler=reject; parser.EntityDeclHandler=reject; parser.ExternalEntityRefHandler=reject
        def start(name,attributes):
            nonlocal depth,tag,attrs,chars
            depth+=1
            if depth>64: raise BudgetError('XML nesting limit')
            if depth==2: tag=name; attrs=attributes; parts.clear(); chars=0
        def text(value):
            nonlocal chars
            if depth>=2:
                chars+=len(value)
                if chars>1_000_000: raise BudgetError('XML record too large')
                parts.append(value)
        def end(name):
            nonlocal depth
            if depth==2: ready.append({'tag':tag,'attributes':attrs,'text':''.join(parts)})
            depth-=1
        parser.StartElementHandler=start; parser.EndElementHandler=end; parser.CharacterDataHandler=text
        with open_input(ctx.root,p) as f:
            while chunk:=f.read(32768):
                parser.Parse(chunk,False)
                for record in ready: yield record
                ready.clear(); await asyncio.sleep(0)
            parser.Parse(b'',True)
        return
    if fmt=='html':
        from html.parser import HTMLParser
        limit=min(ctx.limits.max_bytes,1_000_000)
        class Text(HTMLParser):
            def __init__(self):
                super().__init__(convert_charrefs=True); self.hidden=0; self.pending=[]; self.chars=0; self.ready=[]
            def flush(self):
                text=''.join(self.pending).strip(); self.pending.clear(); self.chars=0
                if text: self.ready.append(text)
            def handle_starttag(self,tag,attrs):
                self.flush()
                if tag in ('script','style'): self.hidden+=1
            def handle_endtag(self,tag):
                self.flush()
                if tag in ('script','style'): self.hidden=max(0,self.hidden-1)
            def handle_comment(self,data): self.flush()
            def handle_decl(self,decl): self.flush()
            def handle_pi(self,data): self.flush()
            def unknown_decl(self,data): self.flush()
            def handle_data(self,data):
                if not self.hidden:
                    self.chars+=len(data)
                    if self.chars>limit: raise BudgetError('HTML text segment limit')
                    self.pending.append(data)
        parser=Text()
        with open_input(ctx.root,p,encoding='utf-8') as f:
            while chunk:=f.read(32768):
                parser.feed(chunk)
                if len(parser.rawdata)>limit: raise BudgetError('HTML tokenizer buffer limit')
                for part in parser.ready: yield {'text':part}
                parser.ready.clear(); await asyncio.sleep(0)
        parser.close(); parser.flush()
        for part in parser.ready: yield {'text':part}
        return
    if fmt not in FORMATS: raise ConfigError('Unsupported input format')
    with open_input(ctx.root,p,encoding=cfg.get('encoding','utf-8-sig'),newline='') as f:
        if fmt in ('csv','tsv'):
            reader=csv.DictReader(f,delimiter='\t' if fmt=='tsv' else ',')
            if not reader.fieldnames or len(set(reader.fieldnames))!=len(reader.fieldnames): raise PipelineError('Missing or duplicate headers')
            for row in reader:
                if None in row or any(v is None for v in row.values()): raise PipelineError('Malformed row')
                yield row
        elif fmt=='jsonl':
            for line in f:
                if line.strip(): yield parse_json(line)
        elif fmt=='json':
            # Small documents benefit from the C decoder's fast materialised path.
            # Large arrays trade a little parsing speed for bounded read-ahead.
            if p.stat().st_size <= 1024**2:
                raw=f.read(ctx.limits.max_bytes+1)
                if len(raw)>ctx.limits.max_bytes: raise BudgetError('JSON input exceeds configured limit')
                data=parse_json(raw)
                for row in data if isinstance(data,list) else [data]: yield row
            else:
                from .json_stream import records as json_records
                for row in json_records(f,max_chars=ctx.limits.max_bytes): yield row
        else:
            for line in f: yield {'text':line.rstrip('\r\n')}

async def transform(ctx,records,cfg,kind):
    if kind in EXTRA_PROCESSORS:
        async for row in extra_transform(ctx,records,cfg,kind): yield row
        return
    seen=None; tmp=None
    if kind=='deduplicate':
        # Disk-backed keys avoid a memory set proportional to the dataset.
        fd,name=tempfile.mkstemp(dir=ctx.store.home); os.close(fd); tmp=Path(name); seen=sqlite3.connect(tmp); seen.execute('CREATE TABLE seen(key TEXT PRIMARY KEY)')
    try:
        async for row in records:
            if kind=='normalise':
                yield {k:' '.join(v.split()) if isinstance(v,str) else v for k,v in row.items()} if isinstance(row,dict) else ' '.join(row.split()) if isinstance(row,str) else row
            elif kind=='deduplicate':
                key=canonical([row.get(k) for k in cfg['fields']]) if 'fields' in cfg and isinstance(row,dict) else canonical(row)
                if seen.execute('INSERT OR IGNORE INTO seen VALUES(?)',(key,)).rowcount: yield row
            elif kind=='select':
                if not isinstance(row,dict): raise PipelineError('Select requires object records')
                yield {k:row[k] for k in cfg['fields'] if k in row}
            elif kind=='filter':
                if isinstance(row,dict) and cfg['field'] in row and canonical(row[cfg['field']])==canonical(cfg['equals']): yield row
            elif kind=='rename':
                if not isinstance(row,dict): raise PipelineError('Rename requires object records')
                new={cfg['mapping'].get(k,k):v for k,v in row.items()}
                if len(new)!=len(row): raise PipelineError('Rename field collision')
                yield new
            elif kind=='validate': validate(row,cfg['schema']); yield row
            else: yield row
    finally:
        if seen: seen.close()
        if tmp: tmp.unlink(missing_ok=True)

async def export(ctx,records,cfg,*,sources=None):
    p=safe_path(ctx.root,cfg['path'],write=True); fmt=format_of(p,cfg)
    if fmt not in OUTPUTS: raise ConfigError('Unsupported output format')
    p.parent.mkdir(parents=True,exist_ok=True)
    if p.exists(): raise PipelineError('Output already exists; overwrite refused')
    fd,name=tempfile.mkstemp(dir=p.parent,prefix='.partial-'); tmp=Path(name); os.close(fd)
    count=0; digest=None
    try:
        if fmt=='jsonl' and sources is not None:
            # JSONL artifacts already contain canonical, newline-terminated records.
            # Verify each source while copying; never publish partially verified bytes.
            total=0; output_hash=hashlib.sha256()
            with tmp.open('wb') as f:
                for a in sources:
                    source_hash=hashlib.sha256(); size=rows=0
                    with ctx.store.open_blob(a) as source:
                        while chunk:=source.read(262144):
                            size+=len(chunk); rows+=chunk.count(b'\n'); total+=len(chunk)
                            if total>ctx.limits.max_bytes: raise BudgetError('Export size limit')
                            source_hash.update(chunk); output_hash.update(chunk); f.write(chunk)
                            await asyncio.sleep(0)
                    ctx.store.check_blob(a,source_hash.hexdigest(),size,rows)
                    count+=rows
                f.flush(); os.fsync(f.fileno())
            digest=output_hash.hexdigest()
        else:
            count=await _write_export(ctx,tmp,records,fmt)
        if tmp.stat().st_size>ctx.limits.max_bytes: raise BudgetError('Export size limit')
        if ctx.store.control(ctx.rid)=='cancel': raise asyncio.CancelledError
        manifest={'path':cfg['path'],'records':count,'format':fmt,'sha256':digest or hash_file(tmp)}
        if ctx.node.output_schema: validate(manifest,ctx.node.output_schema)
        ctx.store.reserve(ctx.rid,[('records',1,ctx.limits.total_records),('bytes',len((canonical(manifest)+'\n').encode()),ctx.limits.total_bytes),('export_bytes',tmp.stat().st_size,ctx.limits.total_bytes)])
        os.link(tmp,p)
        yield manifest
    finally:
        tmp.unlink(missing_ok=True)

async def _write_export(ctx,tmp,records,fmt):
    db=None; count=0
    try:
        if fmt=='sqlite': db=sqlite3.connect(tmp); db.execute('CREATE TABLE records(json TEXT NOT NULL)')
        with tmp.open('a',encoding='utf-8',newline='') as f:
            writer=None; header=None
            if fmt=='json': f.write('[')
            if fmt=='html': f.write('<!doctype html><meta charset="utf-8"><title>Pipeline output</title><pre>')
            async for row in records:
                if fmt in ('csv','tsv'):
                    if not isinstance(row,dict): raise PipelineError('Tabular output requires object records')
                    if writer is None:
                        header=sorted(row); writer=csv.writer(f,delimiter='\t' if fmt=='tsv' else ','); writer.writerow([csv_safe(x) for x in header])
                    if set(row)!=set(header): raise PipelineError('Inconsistent tabular fields')
                    writer.writerow([csv_safe(row[k] if isinstance(row[k],(str,int,float,bool)) or row[k] is None else canonical(row[k])) for k in header])
                elif fmt=='json': f.write((',' if count else '')+canonical(row))
                elif fmt=='jsonl': f.write(canonical(row)+'\n')
                elif fmt=='html': f.write(html.escape(canonical(row))+'\n')
                elif fmt=='sqlite': db.execute('INSERT INTO records VALUES(?)',(canonical(row),))
                else: f.write((str(row.get('text',canonical(row))) if isinstance(row,dict) else str(row))+'\n')
                count+=1
                if count%256==0:
                    f.flush()
                    if tmp.stat().st_size>ctx.limits.max_bytes: raise BudgetError('Export size limit')
                    await asyncio.sleep(0)
            if fmt=='json': f.write(']')
            if fmt=='html': f.write('</pre>')
            f.flush(); os.fsync(f.fileno())
        if db: db.commit(); db.close(); db=None
        return count
    finally:
        if db: db.close()


def hash_file(path,root=None):
    with (open_input(root,path) if root is not None else path.open('rb')) as f: return hashlib.file_digest(f,'sha256').hexdigest()

# Directory input is a bounded, explicit list, not an unrestricted walk.
def input_files(root,cfg,limits):
    import fnmatch
    if cfg.get('format') in ('inline','artifact'): return []
    path=safe_path(root,cfg['path']); fmt=format_of(path,cfg)
    if fmt!='directory':
        if not path.is_file() or path.stat().st_size>limits.max_bytes: raise PipelineError('Missing or oversized input')
        return [path]
    if not path.is_dir(): raise ConfigError('Directory input required')
    patterns=cfg.get('include',[]); recursive=cfg.get('recursive',False)
    if not isinstance(patterns,list) or not patterns or any(not isinstance(x,str) or '/' in x or '\\' in x for x in patterns) or type(recursive) is not bool: raise ConfigError('Directory requires explicit filename patterns')
    result=[]; size=0; visited=0
    for folder,dirs,files in os.walk(path,followlinks=False):
        dirs[:]=[d for d in dirs if not d.startswith('.') and not (Path(folder)/d).is_symlink() and d not in ('output','venv','node_modules','__pycache__') ] if recursive else []
        visited+=len(dirs)+len(files)+1
        if visited>20000: raise BudgetError('Directory traversal limit')
        for name in sorted(files):
            if name.startswith('.') or not any(fnmatch.fnmatchcase(name,pat) for pat in patterns): continue
            candidate=safe_path(root,(Path(folder)/name).relative_to(root).as_posix())
            if format_of(candidate,{}) not in FORMATS-{'directory','inline','artifact'}: continue
            size+=candidate.stat().st_size; result.append(candidate)
            if size>limits.max_bytes or len(result)>1000: raise BudgetError('Directory input budget')
    return sorted(result)

EXTRA_PROCESSORS={'cast','fill_missing','profile','chunk','hash','retrieve','replace_text','flatten','sort','group','statistics'}
def validate_extra(kind,cfg):
    if kind in ('profile','hash'): fields(cfg,[])
    elif kind=='replace_text':
        fields(cfg,['field','old','new'])
        if any(not isinstance(cfg.get(k),str) for k in ('field','old','new')) or not cfg['old']: raise ConfigError('Text replacement requires field, nonempty old and new strings')
    elif kind=='flatten': fields(cfg,[])
    elif kind in ('sort','group','statistics'):
        fields(cfg,['field','max_items']+(['descending'] if kind=='sort' else []))
        from .contracts import integer
        if not isinstance(cfg.get('field'),str) or not cfg['field']: raise ConfigError('Field required')
        integer(cfg.get('max_items',10000),'max_items',1,100000)
        if kind=='sort' and type(cfg.get('descending',False)) is not bool: raise ConfigError('Invalid sort direction')
    elif kind=='cast':
        fields(cfg,['types']); types=cfg.get('types')
        if not isinstance(types,dict) or not types or any(v not in ('string','integer','number','boolean') for v in types.values()): raise ConfigError('Invalid cast types')
    elif kind=='fill_missing':
        fields(cfg,['defaults'])
        if not isinstance(cfg.get('defaults'),dict): raise ConfigError('Missing defaults')
    elif kind=='chunk':
        fields(cfg,['size','overlap']); from .contracts import integer
        size=integer(cfg.get('size',1000),'chunk size',1,100000); integer(cfg.get('overlap',0),'overlap',0,size-1)
    elif kind=='retrieve':
        fields(cfg,['query','limit']); from .contracts import integer
        if not isinstance(cfg.get('query'),str) or not cfg['query'] or len(cfg['query'])>1000: raise ConfigError('Retrieval query required')
        integer(cfg.get('limit',5),'limit',1,100)

async def extra_transform(ctx,records,cfg,kind):
    import math,heapq,re
    count=0; missing={}; types={}; numeric={}; heap=[]; items=[]; item_bytes=0
    if kind in ('sort','group','statistics'):
        import statistics
        async for row in records:
            if not isinstance(row,dict) or cfg['field'] not in row: raise PipelineError('Missing analytical field')
            value=row[cfg['field']]
            if kind=='statistics' and (type(value) not in (int,float) or not math.isfinite(value)): raise PipelineError('Statistics require finite numbers')
            item=row if kind=='sort' else value
            item_bytes+=len(canonical(item).encode())
            if len(items)>=cfg.get('max_items',10000) or item_bytes>min(ctx.limits.max_bytes,16*1024**2): raise BudgetError('Materialised analytics limit')
            items.append(item)
        if kind=='sort':
            try: items.sort(key=lambda r:r[cfg['field']],reverse=cfg.get('descending',False))
            except TypeError: raise PipelineError('Incomparable sort values') from None
            for row in items: yield row
        elif kind=='group':
            from collections import Counter
            for key,n in sorted(Counter(canonical(v) for v in items).items()): yield {'value':parse_json(key),'count':n}
        elif items:
            yield {'count':len(items),'mean':statistics.mean(items),'median':statistics.median(items),'population_stdev':statistics.pstdev(items),'min':min(items),'max':max(items)}
        else: yield {'count':0}
        return
    query=set(re.findall(r'\w+',cfg.get('query','').casefold()))
    async for row in records:
        count+=1
        if kind=='profile':
            if not isinstance(row,dict): raise PipelineError('Profile requires object records')
            for key,value in row.items():
                if key not in types and len(types)>=1000: raise BudgetError('Too many profile fields')
                types.setdefault(key,{}); t=type(value).__name__; types[key][t]=types[key].get(t,0)+1
                if value is None or value=='': missing[key]=missing.get(key,0)+1
                if type(value) in (int,float) and math.isfinite(value):
                    state=numeric.setdefault(key,[0,0.0,value,value]); state[0]+=1; state[1]+=(value-state[1])/state[0]; state[2]=min(state[2],value); state[3]=max(state[3],value)
        elif kind=='retrieve':
            score=len(query&set(re.findall(r'\w+',canonical(row).casefold())))
            if score:
                if len(canonical(row).encode())>min(ctx.limits.max_bytes,262144): raise BudgetError('Retrieval record too large')
                item=(score,-count,row); heapq.heappush(heap,item)
                if len(heap)>cfg.get('limit',5): heapq.heappop(heap)
        elif kind=='replace_text':
            if not isinstance(row,dict) or not isinstance(row.get(cfg['field']),str): raise PipelineError('Replacement requires text field')
            value=row[cfg['field']]; size=len(value)+value.count(cfg['old'])*max(0,len(cfg['new'])-len(cfg['old']))
            if size>min(ctx.limits.max_bytes,1_000_000): raise BudgetError('Replacement expansion limit')
            yield {**row,cfg['field']:value.replace(cfg['old'],cfg['new'])}
        elif kind=='flatten':
            if not isinstance(row,dict): raise PipelineError('Flatten requires object')
            result={}
            def visit(obj,prefix='',depth=0):
                if depth>24: raise BudgetError('Flatten depth limit')
                for k,v in obj.items():
                    key=prefix+k
                    if isinstance(v,dict) and v: visit(v,key+'.',depth+1)
                    else:
                        if key in result: raise PipelineError('Flatten field collision')
                        result[key]=v
            visit(row); yield result
        elif kind=='hash': yield {'sha256':hashlib.sha256(canonical(row).encode()).hexdigest(),'record':row}
        elif kind=='chunk':
            text=row.get('text') if isinstance(row,dict) else row
            if not isinstance(text,str): raise PipelineError('Chunk requires text')
            size=cfg.get('size',1000); step=size-cfg.get('overlap',0)
            for offset in range(0,len(text),step):
                yield {'text':text[offset:offset+size],'source_record':count,'offset':offset}
                if offset+size>=len(text): break
        else:
            if not isinstance(row,dict): raise PipelineError('Transform requires object records')
            result=dict(row)
            if kind=='fill_missing':
                for k,v in cfg['defaults'].items():
                    if result.get(k) is None or result.get(k)=='': result[k]=v
            else:
                for k,t in cfg['types'].items():
                    if k not in result: continue
                    v=result[k]
                    if t=='boolean':
                        if str(v).lower() not in ('true','false','1','0'): raise PipelineError('Invalid boolean')
                        result[k]=str(v).lower() in ('true','1')
                    elif t=='integer':
                        if type(v) is bool or (isinstance(v,float) and not v.is_integer()): raise PipelineError('Lossy integer conversion')
                        result[k]=int(v)
                    elif t=='number': result[k]=float(v)
                    else: result[k]=str(v)
            yield result
    if kind=='profile': yield {'records':count,'fields':{k:{'types':v,'missing':count-sum(v.values())+missing.get(k,0),'numeric':dict(zip(('count','mean','min','max'),numeric[k])) if k in numeric else None} for k,v in types.items()}}
    if kind=='retrieve':
        for score,idx,row in sorted(heap,reverse=True): yield {'score':score,'source_record':-idx,'record':row}


async def join_records(ctx,sources,cfg,input_schema=None):
    """Bounded hash join. Dependencies define left/right; preserve duplicate matches."""
    index={}; size=0
    for i,row in enumerate(ctx.store.records(sources[1])):
        if i>=cfg.get('max_right_records',10000): raise BudgetError('Join right-side record limit')
        if input_schema: validate(row,input_schema)
        if not isinstance(row,dict) or cfg['right_key'] not in row: raise PipelineError('Missing right join key')
        size+=len(canonical(row).encode())
        if size>min(ctx.limits.max_bytes,16*1024**2): raise BudgetError('Join right-side byte limit')
        index.setdefault(canonical(row[cfg['right_key']]),[]).append(row)
        if i%256==0: await asyncio.sleep(0)
    for i,left in enumerate(ctx.store.records(sources[0])):
        if input_schema: validate(left,input_schema)
        if not isinstance(left,dict) or cfg['left_key'] not in left: raise PipelineError('Missing left join key')
        matches=index.get(canonical(left[cfg['left_key']]),[])
        if not matches and cfg.get('mode','inner')=='left': yield {'left':left,'right':None}
        for j,right in enumerate(matches):
            if j%256==0: await asyncio.sleep(0)
            yield {'left':left,'right':right}
        if i%256==0: await asyncio.sleep(0)
