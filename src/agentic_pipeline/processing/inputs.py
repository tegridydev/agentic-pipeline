"""Input dispatch and directory streaming."""
from __future__ import annotations
from contextlib import aclosing
from ..contracts import PipelineError
from ..security import safe_path, open_input
from .formats import format_of, input_files
from .sqlite_input import read_sqlite
from .markup import read_xml, read_html
from .text_input import read_text

async def ingest(ctx,cfg):
    if cfg.get('format')=='artifact':
        for row in ctx.store.records(ctx.store.descriptor(cfg['digest'],verify=False)):
            yield row
        return
    if cfg.get('format')=='inline':
        if 'text' in cfg:
            for line in cfg['text'].splitlines():
                yield {'text':line}
        else:
            for row in cfg['records']:
                yield row
        return
    p=safe_path(ctx.root,cfg['path'])
    fmt=format_of(p,cfg)
    if fmt=='directory':
        for file in input_files(ctx.root,cfg,ctx.limits):
            rel=file.relative_to(ctx.root).as_posix()
            async with aclosing(ingest(ctx, {'path': rel})) as stream:
                async for row in stream:
                    yield {'source': rel, 'record': row}
        return
    if not p.is_file() or p.stat().st_size>ctx.limits.max_bytes:
        raise PipelineError('Missing or oversized input')
    if fmt in ('docx','xlsx'):
        from ..documents import read_documents
        with open_input(ctx.root,p) as f:
            for row in read_documents(f,fmt,ctx.limits.max_bytes):
                yield row
        return
    if fmt == 'sqlite':
        reader = read_sqlite(ctx, p, cfg)
    elif fmt in ('xml', 'html'):
        reader = (read_xml if fmt == 'xml' else read_html)(ctx, p)
    else:
        reader = read_text(ctx, p, cfg, fmt)
    # The engine explicitly closes ingest on cancellation or budget failure.
    # Close its delegated reader synchronously with that lifecycle.
    async with aclosing(reader) as stream:
        async for row in stream:
            yield row
