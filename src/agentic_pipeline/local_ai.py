"""Offline hardware inventory, explicit runtime presets and bounded model management.

A loopback API is a trust boundary, not proof that its server never uses the network.
"""
from __future__ import annotations
import asyncio
import ctypes
import os
import platform
import re
import shutil
import sys
from pathlib import Path
from .contracts import ConfigError, Denied, PipelineError
from .providers import Model, OpenAICompatible, OllamaNative, make_provider, cloud_identifier

# Shared ports are intentional: a successful probe establishes protocol compatibility,
# not the identity of the process listening on the port.
RUNTIMES = {
    'ollama': ('http://127.0.0.1:11434', 'ollama', 'https://ollama.com/', 'Start Ollama with cloud features disabled.'),
    'lm-studio': ('http://127.0.0.1:1234/v1', 'openai', 'https://lmstudio.ai/', 'Start the local server in the Developer tab.'),
    'llama.cpp': ('http://127.0.0.1:8080/v1', 'openai', 'https://github.com/ggml-org/llama.cpp', 'Start llama-server with a local GGUF and bind to 127.0.0.1.'),
    'mlx-lm': ('http://127.0.0.1:8080/v1', 'openai', 'https://github.com/ml-explore/mlx-lm', 'Start the MLX LM server with an already downloaded local model.'),
    'vllm': ('http://127.0.0.1:8000/v1', 'openai', 'https://docs.vllm.ai/', 'Start vLLM with local weights and an appropriate tool parser if required.'),
    'sglang': ('http://127.0.0.1:30000/v1', 'openai', 'https://docs.sglang.ai/', 'Start SGLang using a local model directory.'),
    'localai': ('http://127.0.0.1:8080/v1', 'openai', 'https://localai.io/', 'Start LocalAI with network features disabled.'),
    'unsloth': ('http://127.0.0.1:8888/v1', 'openai', 'https://unsloth.ai/docs/', 'Use the OpenAI-compatible URL displayed by Unsloth; ports and authentication can vary.'),
    'koboldcpp': ('http://127.0.0.1:5001/v1', 'openai', 'https://github.com/LostRuins/koboldcpp', 'Start KoboldCpp with a local model and confirm its API URL.'),
    'jan': ('http://127.0.0.1:1337/v1', 'openai', 'https://docs.jan.ai/desktop/api-server', 'Enable the local API server and select a downloaded model.'),
    'textgen': ('http://127.0.0.1:5000/v1', 'openai', 'https://github.com/oobabooga/textgen', 'Enable its OpenAI-compatible API and load a local model.'),
    'docker-model-runner': ('http://127.0.0.1:12434/engines/v1', 'openai', 'https://docs.docker.com/ai/model-runner/', 'Enable local TCP access and select a downloaded model; never expose the unauthenticated API publicly.'),
    'custom': ('http://127.0.0.1:8000/v1', 'openai', '', 'Enter the exact compatible loopback endpoint.'),
}
# Footprints are catalogue estimates, not allocation measurements. No model quality claims.
CATALOGUE = [
    ('bonsai-2:2b', .911, 6, 'Experimental tiny', 'Review upstream model card', None, None, 'https://ollama.com/library/bonsai-2'),
    ('bonsai-2:4b', 1.6, 8, 'Experimental lightweight', 'Review upstream model card', None, None, 'https://ollama.com/library/bonsai-2'),
    ('granite4.2:3b', 2.2, 8, 'Lightweight', 'Apache-2.0', 1.0, .95, 'https://ollama.com/library/granite4.2'),
    ('qwen3.5:4b', 4.0, 12, 'Balanced small', 'Apache-2.0', None, None, 'https://ollama.com/library/qwen3.5'),
    ('granite4.2:8b', 5.3, 16, 'Business workflows', 'Apache-2.0', 1.0, .95, 'https://ollama.com/library/granite4.2'),
    ('qwen3.5:9b', 7.6, 16, 'Balanced', 'Apache-2.0', None, None, 'https://ollama.com/library/qwen3.5'),
    ('bonsai-2:9b', 3.2, 12, 'Experimental compressed', 'Review upstream model card', None, None, 'https://ollama.com/library/bonsai-2'),
    ('qwen3.5:27b', 20.0, 32, 'Advanced', 'Apache-2.0', None, None, 'https://ollama.com/library/qwen3.5'),
    ('ornith-1.5:9b', 6.6, 16, 'Agentic candidate', 'Review upstream model card', None, None, 'https://ollama.com/library/ornith-1.5'),
    ('bonsai-2:27b', 8.3, 24, 'Experimental compressed', 'Review upstream model card', None, None, 'https://ollama.com/library/bonsai-2'),
    ('gpt-oss:20b', 14.0, 32, 'Reasoning', 'Apache-2.0', None, None, 'https://ollama.com/library/gpt-oss'),
    ('qwen3.8:27b', 18.0, 32, 'Advanced reasoning', 'Review upstream model card', None, None, 'https://ollama.com/library/qwen3.8'),
    ('qwen3-embedding:0.6b', 1.2, 8, 'Embeddings', 'Apache-2.0', None, None, 'https://ollama.com/library/qwen3-embedding'),
]


def hardware(root: Path) -> dict:
    """Best-effort host RAM and free disk. No drivers, shell commands or telemetry."""
    total = available = None
    system = platform.system()
    try:
        if system == 'Linux':
            with open('/proc/meminfo', encoding='ascii') as f:
                info = {line.split(':')[0]: int(line.split()[1])*1024 for line in f if line.startswith(('MemTotal:', 'MemAvailable:'))}
            total, available = info['MemTotal'], info['MemAvailable']
            # cgroup v2 container limits, where exposed. Unknown on other arrangements.
            limit_file=Path('/sys/fs/cgroup/memory.max'); current_file=Path('/sys/fs/cgroup/memory.current')
            if limit_file.is_file() and current_file.is_file():
                raw=limit_file.read_text().strip()
                if raw!='max':
                    limit=int(raw); total=min(total,limit); available=min(available,max(0,limit-int(current_file.read_text())))
        elif system == 'Darwin':
            libc=ctypes.CDLL(None, use_errno=True); value=ctypes.c_uint64(); size=ctypes.c_size_t(ctypes.sizeof(value))
            if libc.sysctlbyname(b'hw.memsize',ctypes.byref(value),ctypes.byref(size),None,0)==0: total=value.value
        elif system == 'Windows':
            class Status(ctypes.Structure):
                _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(k,ctypes.c_ulonglong) for k in ('total','avail','page_total','page_avail','virtual_total','virtual_avail','extended')]
            status=Status();status.length=ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)): total,available=status.total,status.avail
        elif hasattr(os,'sysconf'):
            total=os.sysconf('SC_PHYS_PAGES')*os.sysconf('SC_PAGE_SIZE')
    except (OSError, ValueError, KeyError, AttributeError): pass
    disk=None
    try:
        parent=root.resolve()
        while not parent.exists() and parent!=parent.parent: parent=parent.parent
        disk=shutil.disk_usage(parent).free
    except OSError: pass
    return {'os':system,'architecture':platform.machine(),'cpu_threads':os.cpu_count(),'ram_bytes':total,'available_ram_bytes':available,'workspace_free_bytes':disk,'unified_memory_possible':system=='Darwin' and platform.machine()=='arm64','gpu_vram_bytes':None,'note':'GPU VRAM is not measured. Model store may be on a different disk. Fit is an estimate, not a guarantee.'}


def model_catalogue(root: Path) -> dict:
    info=hardware(root); total=(info['ram_bytes'] or 0)/1024**3; free=(info['available_ram_bytes'] or 0)/1024**3
    rows=[]
    for tag,size,minimum,role,licence,temp,top_p,source in CATALOGUE:
        # Account for weights, context/runtime overhead and OS headroom, not just download size.
        fits=total>=minimum-0.5 and (not info['available_ram_bytes'] or free>=size*1.25+1)
        rows.append({'tag':tag,'download_gb_estimate':size,'minimum_ram_gib_estimate':minimum,'role':role,'licence':licence,'temperature':temp,'top_p':top_p,'source':source,'fit':'candidate' if fits else 'review','pull_command':'ollama pull '+tag})
    return {'hardware':info,'models':rows,'runtimes':[{'id':key,'url':v[0],'protocol':v[1],'source':v[2],'instructions':v[3]} for key,v in RUNTIMES.items()],'review_date':'2026-12-02'}


def local_config(runtime, model, *, url=None, key_env='', structured=False, tools=False, embeddings=False, context_tokens=0, thinking=None, temperature=None, top_p=None, keep_alive_seconds=None, expected_digest='', require_local_model=False, timeout_seconds=120):
    if runtime not in RUNTIMES: raise ConfigError('Unknown runtime preset')
    base, protocol, _, _=RUNTIMES[runtime]
    if not isinstance(model,str) or not 1<=len(model)<=256 or any(ord(c)<32 for c in model) or cloud_identifier(model): raise Denied('Invalid or cloud model identifier')
    raw={'base_url':base if url is None else url,'model':model,'protocol':protocol,'external':False,'key_env':key_env,'structured':structured,'tools':tools,'embeddings':embeddings,'context_tokens':context_tokens,'thinking':thinking,'temperature':temperature,'top_p':top_p,'keep_alive_seconds':keep_alive_seconds,'expected_digest':expected_digest,'require_local_model':require_local_model,'timeout_seconds':timeout_seconds}
    return Model.parse(raw)


async def probe_runtime(runtime, url=None, key_env=''):
    provider=make_provider(local_config(runtime,'discovery',url=url,key_env=key_env),timeout=3)
    names=await provider.discover()
    return {'runtime':runtime,'models':list(dict.fromkeys(n for n in names if 0<len(n)<=256 and not cloud_identifier(n) and all(ord(c)>=32 for c in n)))[:100], 'note':'Protocol reachable; runtime identity and offline isolation not established.'}


async def llama_health(url, key_env=''):
    """Native llama.cpp readiness probe (no inference or server mutation)."""
    model=local_config('llama.cpp','discovery',url=url,key_env=key_env)
    if not model.endpoint().endswith('/v1'): raise ConfigError('Use the llama.cpp /v1 API address')
    provider=OpenAICompatible(model,timeout=3)
    raw=await asyncio.to_thread(provider._request,'/health')
    if not isinstance(raw,dict) or raw.get('status')!='ok': raise PipelineError('llama.cpp readiness not confirmed')
    return {'ready':True,'note':'Native health endpoint reports ready; model capabilities remain unverified.'}


async def capability_probe(model: Model, mode='json'):
    """Synthetic requests only; tool calls are inspected, never executed."""
    provider=make_provider(model)
    if model.external: raise Denied('Local capability probe requires a loopback endpoint')
    if mode=='embedding':
        vectors=await provider.embed(['synthetic sample one','synthetic sample two'])
        return {'mode':mode,'passed':True,'dimensions':len(vectors[0])}
    schema={'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok'],'additionalProperties':False}
    tools=[{'type':'function','function':{'name':'probe','description':'Return a synthetic fixture. Call with value 7.','parameters':{'type':'object','properties':{'value':{'type':'integer'}},'required':['value'],'additionalProperties':False}}}] if mode=='tool' else []
    if mode not in ('json','tool'): raise ConfigError('Unknown probe mode')
    response=await provider.chat([{'role':'user','content':'Call the probe tool with value 7.' if tools else 'Return exactly one JSON object: {"ok": true}.'}],tools=tools,schema=None if tools else schema,max_tokens=512)
    from .contracts import parse_json
    msg=response['message']; calls=msg.get('tool_calls') or []
    try:
        if tools:
            args=parse_json(calls[0]['function']['arguments']) if len(calls)==1 else None
            passed=isinstance(args,dict) and set(args)=={'value'} and type(args['value']) is int and args['value']==7 and calls[0]['function']['name']=='probe'
        else:
            obj=parse_json(msg['content'])
            passed=not calls and isinstance(obj,dict) and set(obj)=={'ok'} and obj['ok'] is True
    except (ValueError,TypeError,KeyError,PipelineError): passed=False
    return {'mode':mode,'passed':passed,'note':'Synthetic capability probe; not a model quality or security benchmark.'}


class LMStudioManagement(OpenAICompatible):
    """Native v1 model management, separate from OpenAI-compatible inference."""
    def __init__(self,url,key_env='',timeout=120):
        root=url.rstrip('/')
        if root.endswith('/v1'): root=root[:-3]
        model=Model.parse({'base_url':root,'model':'management','key_env':key_env})
        super().__init__(model,timeout)
    async def inventory(self):
        raw=await asyncio.to_thread(self._request,'/api/v1/models')
        if not isinstance(raw,dict) or not isinstance(raw.get('models'),list): raise PipelineError('Invalid LM Studio inventory')
        # Exclude arbitrary metadata and paths from the browser response.
        return [{'key':r['key'],'type':r.get('type'),'loaded':bool(r.get('loaded_instances'))} for r in raw['models'][:100] if isinstance(r,dict) and isinstance(r.get('key'),str) and not cloud_identifier(r['key'])]
    async def unload(self,instance_id):
        if not isinstance(instance_id,str) or not 1<=len(instance_id)<=256 or any(ord(c)<32 for c in instance_id): raise ConfigError('Invalid loaded instance identifier')
        result=await asyncio.to_thread(self._request,'/api/v1/models/unload',{'instance_id':instance_id})
        if not isinstance(result,dict) or result.get('instance_id')!=instance_id: raise PipelineError('LM Studio unload not confirmed')
        return {'requested_instance':instance_id,'response_received':True}
    async def load(self,key,context=8192):
        from .contracts import integer
        integer(context,'context length',512,32768)
        if not any(r['key']==key for r in await self.inventory()): raise Denied('Select an installed LM Studio model')
        result=await asyncio.to_thread(self._request,'/api/v1/models/load',{'model':key,'context_length':context})
        if not isinstance(result,dict) or result.get('status')!='loaded' or not isinstance(result.get('instance_id'),str): raise PipelineError('LM Studio load not confirmed')
        return {'instance_id':result['instance_id'],'status':'loaded'}


async def pull_ollama(tag, *, expected_digest, approved=False):
    """Explicit online action. Verify the manifest digest reported by a trusted local server.

    No cryptographic publisher attestation and no automatic connection activation.
    """
    if approved is not True or tag not in {row[0] for row in CATALOGUE}: raise Denied('Select a catalogue model and explicitly approve the network download')
    if not isinstance(expected_digest,str) or not re.fullmatch(r'[0-9a-f]{64}',expected_digest): raise ConfigError('Full independently obtained expected manifest SHA-256 required')
    model=local_config('ollama',tag,expected_digest=expected_digest,require_local_model=True)
    provider=OllamaNative(model,timeout=1800)
    raw=await asyncio.to_thread(provider._request,'/api/pull',{'model':tag,'stream':False})
    if not isinstance(raw,dict) or raw.get('status')!='success': raise PipelineError('Model pull did not report success')
    await provider.verify_local()
    return {'model':tag,'manifest_digest':expected_digest,'verified_against_expected':True,'activated':False}
