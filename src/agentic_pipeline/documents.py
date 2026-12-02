"""Bounded inert OOXML extraction; not a full Word/Excel renderer.

Never extracts archive members to the filesystem, evaluates formulas, resolves
relationships, fetches external references or executes embedded content.
"""
from __future__ import annotations
import re,zipfile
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
                text=''.join(t.text or '' for t in paragraph.iter(ns+'t'))
                if text: yield {'paragraph':i,'text':text}
            return
        ns='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
        strings=[]
        if 'xl/sharedStrings.xml' in names:
            strings=[''.join(t.text or '' for t in si.iter(ns+'t')) for si in member('xl/sharedStrings.xml').iter(ns+'si')]
        sheets=sorted(name for name in names if re.fullmatch(r'xl/worksheets/sheet[0-9]+\.xml',name))
        if not sheets: raise PipelineError('No supported worksheet XML found')
        for name in sheets:
            for idx,row in enumerate(member(name).iter(ns+'row'),1):
                cells={}
                for cell in row.findall(ns+'c'):
                    ref=cell.get('r'); kind=cell.get('t'); value=cell.findtext(ns+'v')
                    if not ref or not re.fullmatch(r'[A-Z]{1,3}[1-9][0-9]{0,6}',ref) or ref in cells: raise PipelineError('Invalid or duplicate worksheet cell reference')
                    if cell.find(ns+'f') is not None: continue # Never expose cached formula values as facts.
                    if kind=='s':
                        try:
                            index=int(value)
                            if not 0<=index<len(strings): raise ValueError
                            value=strings[index]
                        except (ValueError,TypeError): raise PipelineError('Invalid shared string index') from None
                    elif kind=='inlineStr': value=''.join(t.text or '' for t in cell.iter(ns+'t'))
                    cells[ref]=value
                yield {'worksheet':name,'row':row.get('r',str(idx)),'cells':cells}
