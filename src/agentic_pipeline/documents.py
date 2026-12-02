"""Bounded inert OOXML extraction; not a full Word/Excel renderer.

Never extracts archive members to the filesystem, evaluates formulas, resolves
relationships, fetches external references or executes embedded content.
"""
from __future__ import annotations
import zipfile
from pathlib import PurePosixPath
from .validation_primitives import ascii_digits
from typing import BinaryIO
from xml.parsers import expat
from xml.etree import ElementTree as ET
from .contracts import PipelineError,BudgetError


def xml_tree(raw: bytes):
    parser=expat.ParserCreate(namespace_separator='}'); depth=0
    builder=ET.TreeBuilder()
    def qualify(name): return '{'+name if '}' in name else name
    def reject(*args): raise PipelineError('XML DTD/entity declarations prohibited')
    def start(name,attributes):
        nonlocal depth
        depth+=1
        if depth>64: raise BudgetError('OOXML nesting limit')
        builder.start(qualify(name),{qualify(k):v for k,v in attributes.items()})
    def end(name):
        nonlocal depth
        builder.end(qualify(name)); depth-=1
    parser.StartDoctypeDeclHandler=reject; parser.EntityDeclHandler=reject; parser.ExternalEntityRefHandler=reject
    parser.StartElementHandler=start; parser.EndElementHandler=end; parser.CharacterDataHandler=builder.data
    parser.Parse(raw,True)
    return builder.close()


def valid_cell_reference(ref):
    if not isinstance(ref,str): return False
    i=0
    while i<len(ref) and 'A'<=ref[i]<='Z': i+=1
    if not 1<=i<=3: return False
    number=ref[i:]
    if not ascii_digits(number) or number.startswith('0') or len(number)>7: return False
    column=0
    for letter in ref[:i]: column=column*26+ord(letter)-64
    return column<=16384 and int(number)<=1048576


def read_documents(path: BinaryIO,fmt: str,max_bytes: int):
    with zipfile.ZipFile(path) as z:
        infos=z.infolist(); names={i.filename:i for i in infos}
        if len(infos)>2000 or len(names)!=len(infos): raise BudgetError('Invalid or excessive OOXML entries')
        if sum(i.file_size for i in infos)>min(max_bytes,32*1024**2): raise BudgetError('OOXML expansion limit')
        def member(name):
            i=names.get(name)
            if i is None: raise PipelineError('Missing OOXML component')
            if i.flag_bits&1 or i.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED) or i.file_size>min(max_bytes,4*1024**2) or i.file_size>max(i.compress_size,1)*1000: raise BudgetError('Unsupported or excessive OOXML member')
            with z.open(i) as f:
                raw=f.read(min(max_bytes,4*1024**2)+1)
            if len(raw)>min(max_bytes,4*1024**2): raise BudgetError('OOXML member limit')
            return xml_tree(raw)
        if fmt=='docx':
            ns='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
            doc=member('word/document.xml')
            for i,paragraph in enumerate(doc.iter(ns+'p'),1):
                parts=[]
                for t in paragraph.iter():
                    if t.tag==ns+'t': parts.append(t.text or '')
                    elif t.tag==ns+'tab': parts.append('\t')
                    elif t.tag in (ns+'br',ns+'cr'): parts.append('\n')
                text=''.join(parts)
                if text: yield {'paragraph':i,'text':text}
            return
        ns='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
        strings=[]
        if 'xl/sharedStrings.xml' in names:
            strings=[''.join(t.text or '' for t in si.iter(ns+'t')) for si in member('xl/sharedStrings.xml').iter(ns+'si')]
        # Use workbook-declared sheet order and names, resolving only internal
        # worksheet parts in the existing archive. Legacy minimal fixtures have
        # no workbook metadata; use numeric part ordering for those only.
        sheets=[]
        if 'xl/workbook.xml' in names:
            relns='{http://schemas.openxmlformats.org/package/2006/relationships}'
            ridns='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
            relationships={}
            for rel in member('xl/_rels/workbook.xml.rels').iter(relns+'Relationship'):
                rid=rel.get('Id')
                if not rid or rid in relationships: raise PipelineError('Invalid workbook relationship')
                relationships[rid]=rel
            for sheet in member('xl/workbook.xml').iter(ns+'sheet'):
                rel=relationships.get(sheet.get(ridns+'id'))
                if rel is None: raise PipelineError('Missing worksheet relationship')
                if not rel.get('Type','').endswith('/worksheet') or rel.get('TargetMode','Internal')!='Internal':
                    raise PipelineError('Unsupported workbook sheet relationship')
                target=rel.get('Target','')
                name=target.lstrip('/') if target.startswith('/') else 'xl/'+target
                part=PurePosixPath(name)
                if not target or part.as_posix()!=name or '..' in part.parts or '\\' in name or ':' in name or not name.startswith('xl/worksheets/') or name not in names:
                    raise PipelineError('Unsafe worksheet relationship')
                sheets.append((name,sheet.get('name') or name))
        else:
            parts=[]
            for name in names:
                suffix=name.removeprefix('xl/worksheets/sheet').removesuffix('.xml')
                if name.startswith('xl/worksheets/sheet') and name.endswith('.xml') and ascii_digits(suffix):
                    parts.append((int(suffix),name))
            sheets=[(name,name) for _,name in sorted(parts)]
        if not sheets: raise PipelineError('No supported worksheet XML found')
        for name,sheet_name in sheets:
            for idx,row in enumerate(member(name).iter(ns+'row'),1):
                cells={}
                formulas={}
                for cell in row.findall(ns+'c'):
                    ref=cell.get('r'); kind=cell.get('t'); value=cell.findtext(ns+'v')
                    if not valid_cell_reference(ref) or ref in cells or ref in formulas: raise PipelineError('Invalid or duplicate worksheet cell reference')
                    formula=cell.find(ns+'f')
                    if formula is not None:
                        # Formula text and cached result are inert metadata, not
                        # an evaluated or authoritative value.
                        formulas[ref]={'formula':formula.text or '', 'attributes':dict(formula.attrib), 'cached_value':value, 'value_type':kind, 'evaluated':False}
                        continue
                    if kind=='s':
                        try:
                            index=int(value)
                            if not 0<=index<len(strings): raise ValueError
                            value=strings[index]
                        except (ValueError,TypeError): raise PipelineError('Invalid shared string index') from None
                    elif kind=='inlineStr': value=''.join(t.text or '' for t in cell.iter(ns+'t'))
                    cells[ref]=value
                yield {'worksheet':name,'sheet_name':sheet_name,'row':row.get('r',str(idx)),'cells':cells,'formulas':formulas}
