"""Public source-checkout SDK."""
from .contracts import Pipeline, Node, Limits, PipelineError, DataEnvelope, compose
__version__='0.9.10'
def __getattr__(name):
    if name in ('Engine','Processor'):
        from . import engine as module
    elif name in ('Model','Provider'):
        from . import providers as module
    else: raise AttributeError(name)
    value=getattr(module,name); globals()[name]=value; return value

def __dir__(): return sorted(set(globals())|set(__all__))
__all__=['Pipeline','Node','Limits','PipelineError','Engine','Processor','Model','Provider','DataEnvelope','compose']
