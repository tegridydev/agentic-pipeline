"""Bounded markup reader."""
from __future__ import annotations
import asyncio
from ..contracts import PipelineError, BudgetError
from ..security import open_input

async def read_xml(ctx, p):
    # Expat never gets an external entity handler; reject all DTDs before expansion.
    from xml.parsers import expat
    parser=expat.ParserCreate()
    depth=0
    ready=[]
    parts=[]
    tag=None
    attrs={}
    chars=0
    def reject(*args):
        raise PipelineError('XML DTD/entity declarations prohibited')
    parser.StartDoctypeDeclHandler=reject
    parser.EntityDeclHandler=reject
    parser.ExternalEntityRefHandler=reject
    def start(name,attributes):
        nonlocal depth,tag,attrs,chars
        depth+=1
        if depth>64:
            raise BudgetError('XML nesting limit')
        if depth==2:
            tag=name
            attrs=attributes
            parts.clear()
            chars=0
    def text(value):
        nonlocal chars
        if depth>=2:
            chars+=len(value)
            if chars>1_000_000:
                raise BudgetError('XML record too large')
            parts.append(value)
    def end(name):
        nonlocal depth
        if depth==2:
            ready.append({'tag':tag,'attributes':attrs,'text':''.join(parts)})
        depth-=1
    parser.StartElementHandler=start
    parser.EndElementHandler=end
    parser.CharacterDataHandler=text
    with open_input(ctx.root,p) as f:
        while chunk:=f.read(32768):
            parser.Parse(chunk,False)
            for record in ready:
                yield record
            ready.clear()
            await asyncio.sleep(0)
        parser.Parse(b'',True)


async def read_html(ctx, p):
    from html.parser import HTMLParser
    limit=min(ctx.limits.max_bytes,1_000_000)
    class Text(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.hidden=0
            self.pending=[]
            self.chars=0
            self.ready=[]
        def flush(self):
            text=''.join(self.pending).strip()
            self.pending.clear()
            self.chars=0
            if text:
                self.ready.append(text)
        def handle_starttag(self,tag,attrs):
            self.flush()
            if tag in ('script','style'):
                self.hidden+=1
        def handle_endtag(self,tag):
            self.flush()
            if tag in ('script','style'):
                self.hidden=max(0,self.hidden-1)
        def handle_comment(self,data):
            self.flush()
        def handle_decl(self,decl):
            self.flush()
        def handle_pi(self,data):
            self.flush()
        def unknown_decl(self,data):
            self.flush()
        def handle_data(self,data):
            if not self.hidden:
                self.chars+=len(data)
                if self.chars>limit:
                    raise BudgetError('HTML text segment limit')
                self.pending.append(data)
    parser=Text()
    with open_input(ctx.root,p,encoding='utf-8') as f:
        while chunk:=f.read(32768):
            parser.feed(chunk)
            if len(parser.rawdata)>limit:
                raise BudgetError('HTML tokenizer buffer limit')
            for part in parser.ready:
                yield {'text':part}
            parser.ready.clear()
            await asyncio.sleep(0)
    parser.close()
    parser.flush()
    for part in parser.ready:
        yield {'text':part}
