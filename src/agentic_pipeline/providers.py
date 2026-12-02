"""Provider protocol and OpenAI-compatible transport. Only trusted configuration sets URLs."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Protocol
import asyncio, os, ipaddress, urllib.request, urllib.error, urllib.parse, json, re, socket, ssl, http.client, math, uuid
from .contracts import ConfigError, Denied, PipelineError, TransientError, parse_json, fields

@dataclass(frozen=True)
class Model:
    base_url: str
    model: str
    key_env: str = ''
    external: bool = False
    tools: bool = False
    structured: bool = False
    protocol: str = "openai"
    min_request_interval_ms: int = 0
    temperature: float | None = None
    top_p: float | None = None
    context_tokens: int = 0
    thinking: bool | None = None
    keep_alive_seconds: int | None = None
    embeddings: bool = False
    require_local_model: bool = False
    expected_digest: str = ""
    timeout_seconds: int = 120
    @classmethod
    def parse(cls,raw):
        fields(raw,cls.__dataclass_fields__)
        if any(not isinstance(raw.get(k),str) or not raw[k] for k in ('base_url','model')): raise ConfigError('Provider URL and model required')
        for k in ('external','tools','structured','embeddings','require_local_model'):
            if k in raw and type(raw[k]) is not bool: raise ConfigError('Invalid capability flag')
        if len(raw['base_url'])>2048 or len(raw['model'])>256 or any(ord(c)<32 or ord(c)==127 or 0xD800<=ord(c)<=0xDFFF for c in raw['model']): raise ConfigError('Invalid provider model identifier or URL length')
        if not raw.get('external',False) and cloud_identifier(raw['model']): raise Denied('Cloud model identifier blocked for local provider')
        key=raw.get('key_env','')
        if not isinstance(key,str) or key and not re.fullmatch('[A-Za-z_][A-Za-z0-9_]*',key): raise ConfigError('Invalid environment variable name')
        from .contracts import integer
        integer(raw.get('min_request_interval_ms',0),'min request interval',0,60000)
        integer(raw.get('timeout_seconds',120),'model timeout',1,1800)
        integer(raw.get('context_tokens',0),'model context',0,262144)
        if raw.get('keep_alive_seconds') is not None: integer(raw['keep_alive_seconds'],'keep alive',0,3600)
        for key,maximum in [('temperature',2),('top_p',1)]:
            v=raw.get(key)
            if v is not None and (type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=maximum): raise ConfigError('Invalid sampling parameter')
        if raw.get('thinking') is not None and type(raw['thinking']) is not bool: raise ConfigError('Invalid thinking setting')
        digest=raw.get('expected_digest','')
        if not isinstance(digest,str) or digest and not re.fullmatch(r'[a-f0-9]{64}',digest): raise ConfigError('Expected full SHA-256 manifest digest')
        m=cls(**raw); m.endpoint()
        if (m.require_local_model or digest) and m.protocol!='ollama': raise ConfigError('Installed-model pinning is supported for native Ollama only')
        if m.protocol!='ollama' and (m.thinking is not None or m.keep_alive_seconds is not None or m.context_tokens): raise ConfigError('Configure context, thinking and residency in this inference server')
        if m.protocol not in ("openai","ollama"): raise ConfigError("Unsupported provider protocol")
        if m.protocol=="ollama" and m.external: raise ConfigError("Native Ollama is local-only")
        return m
    def endpoint(self):
        if any(ord(c)<32 or ord(c)==127 or 0xD800<=ord(c)<=0xDFFF or c==chr(92) for c in self.base_url): raise ConfigError('Invalid provider URL')
        u=urllib.parse.urlsplit(self.base_url)
        if u.scheme not in ('http','https') or not u.hostname or u.username or u.password or u.query or u.fragment or any(c.isspace() for c in self.base_url): raise ConfigError('Invalid provider URL')
        try: local=ipaddress.ip_address(u.hostname).is_loopback
        except ValueError: local=False
        if not self.external and not local: raise Denied('Local providers require literal loopback IP')
        if self.external:
            try: addr=ipaddress.ip_address(u.hostname)
            except ValueError: addr=None
            if addr is not None and not public_ip(u.hostname): raise Denied('Non-public external IP blocked')
            if u.hostname.lower()=='localhost' or u.hostname.lower().endswith('.localhost'): raise Denied('External localhost blocked')
        try: port=u.port
        except ValueError: raise ConfigError('Invalid endpoint port') from None
        if port is not None and not 1<=port<=65535: raise ConfigError('Invalid endpoint port')
        if self.protocol=='ollama' and u.path not in ('','/'): raise ConfigError('Ollama native base URL must not include a path')
        if self.protocol not in ('openai','ollama'): raise ConfigError('Unsupported provider protocol')
        if self.protocol=='ollama' and self.external: raise ConfigError('Unsupported native Ollama configuration')
        if self.external and u.scheme!='https': raise Denied('External providers require HTTPS')
        return self.base_url.rstrip('/')

def public_ip(value):
    addr=ipaddress.ip_address(value)
    if getattr(addr,'scope_id',None): return False
    addr=getattr(addr,'ipv4_mapped',None) or addr
    # Exclude transition mechanisms and reserved ranges even on interpreters
    # whose is_global classification predates the latest IANA tables.
    if addr.version==6 and (addr.sixtofour is not None or addr.teredo is not None or addr in ipaddress.IPv6Network('64:ff9b::/96') or addr in ipaddress.IPv6Network('64:ff9b:1::/48')): return False
    return addr.is_global and not (addr.is_multicast or addr.is_reserved or addr.is_loopback or addr.is_link_local or addr.is_unspecified or addr.is_private)

class Provider(Protocol):
    async def chat(self,messages:list[dict],*,tools:list[dict],schema:dict|None,max_tokens:int) -> dict: ...

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

class OpenAICompatible:
    def __init__(self,model:Model,timeout=30): self.model=model; self.timeout=timeout
    def _request(self,path,body=None):
        headers={'Accept':'application/json','Content-Type':'application/json'}
        if self.model.key_env:
            key=os.getenv(self.model.key_env)
            if not key: raise ConfigError('Provider key environment variable missing')
            if any(ord(c)<33 or ord(c)>126 for c in key) or len(key)>8192: raise ConfigError('Invalid provider credential format')
            headers['Authorization']='Bearer '+key
        if self.model.external: return self._external(path,body,headers)
        request=urllib.request.Request(self.model.endpoint()+path,data=json.dumps(body,allow_nan=False).encode() if body is not None else None,headers=headers)
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
        try:
            with opener.open(request,timeout=self.timeout) as response:
                raw=response.read(4_000_001)
                if len(raw)>4_000_000: raise PipelineError('Provider response too large')
        except urllib.error.HTTPError as e:
            if e.code in (429,500,502,503,504): raise TransientError(f'Provider HTTP {e.code}') from None
            raise PipelineError(f'Provider HTTP {e.code}') from None
        except (urllib.error.URLError,TimeoutError,ConnectionError): raise TransientError('Provider connection failure') from None
        try: return parse_json(raw.decode('utf-8'))
        except (ValueError,UnicodeError,ConfigError): raise PipelineError('Invalid provider JSON') from None
    def _external(self,path,body,headers):
        # Resolve once, validate every address, then connect directly to the selected IP.
        # TLS still verifies the configured hostname. No redirects or proxy environment.
        u=urllib.parse.urlsplit(self.model.endpoint()); host=u.hostname; port=u.port or 443
        try: addresses=socket.getaddrinfo(host,port,type=socket.SOCK_STREAM)
        except OSError: raise TransientError('Provider DNS failure') from None
        if not addresses or any(not public_ip(a[4][0]) or (a[0]==socket.AF_INET6 and a[4][3]!=0) for a in addresses): raise Denied('Non-public DNS address blocked')
        family,kind,proto,_,address=addresses[0]
        class PinnedHTTPS(http.client.HTTPSConnection):
            def connect(inner):
                sock=socket.socket(family,kind,proto); sock.settimeout(inner.timeout)
                try:
                    sock.connect(address)
                    inner.sock=inner._context.wrap_socket(sock,server_hostname=host)
                except BaseException: sock.close(); raise
        conn=PinnedHTTPS(host,port,timeout=self.timeout,context=ssl.create_default_context())
        try:
            conn.request('POST' if body is not None else 'GET',u.path.rstrip('/')+path,body=json.dumps(body,allow_nan=False).encode() if body is not None else None,headers=headers)
            with conn.getresponse() as response:
                if response.status in (429,500,502,503,504): raise TransientError(f'Provider HTTP {response.status}')
                if response.status!=200: raise PipelineError(f'Provider HTTP {response.status}')
                raw=response.read(4_000_001)
                if len(raw)>4_000_000: raise PipelineError('Provider response too large')
            return parse_json(raw.decode('utf-8'))
        except (OSError,http.client.HTTPException): raise TransientError('Provider connection failure') from None
        except (ValueError,UnicodeError,ConfigError): raise PipelineError('Invalid provider JSON') from None
        finally: conn.close()
    async def discover(self):
        r=await asyncio.to_thread(self._request,'/models')
        try: return [x['id'] for x in r['data'] if isinstance(x.get('id'),str)]
        except (KeyError,TypeError,AttributeError): raise PipelineError('Invalid model discovery response') from None
    async def chat(self,messages,*,tools,schema,max_tokens):
        payload={'model':self.model.model,'messages':messages,'max_tokens':max_tokens,'stream':False}
        for key in ('temperature','top_p'):
            if getattr(self.model,key) is not None: payload[key]=getattr(self.model,key)
        if tools:
            if not self.model.tools: raise ConfigError('Tool capability disabled')
            payload['tools']=tools
        if schema and self.model.structured: payload['response_format']={'type':'json_schema','json_schema':{'name':'pipeline_output','schema':schema}}
        r=await asyncio.to_thread(self._request,'/chat/completions',payload)
        try:
            msg=r['choices'][0]['message']; finish=r['choices'][0].get('finish_reason')
            if finish=='length': raise PipelineError('Model output truncated')
            if not isinstance(msg,dict): raise TypeError
            return {'message':msg,'usage':r.get('usage',{})}
        except (KeyError,IndexError,TypeError,AttributeError): raise PipelineError('Invalid chat response') from None

    async def embed(self,texts):
        embedding_inputs(self.model,texts)
        r=await asyncio.to_thread(self._request,'/embeddings',{'model':self.model.model,'input':texts})
        try:
            data=r['data']; indices=[x['index'] for x in data]
            if any(type(i) is not int for i in indices) or sorted(indices)!=list(range(len(texts))): raise ValueError
            vectors=[x['embedding'] for x in sorted(data,key=lambda x:x['index'])]
        except (TypeError,KeyError,ValueError,AttributeError): raise PipelineError('Invalid embedding response') from None
        return checked_vectors(vectors,len(texts))


def embedding_inputs(model,texts):
    if not model.embeddings: raise ConfigError('Embedding capability disabled')
    if not isinstance(texts,list) or not 1<=len(texts)<=32 or any(not isinstance(t,str) or not t or len(t)>16000 for t in texts) or sum(len(t) for t in texts)>64000: raise ConfigError('Invalid embedding batch')


def checked_vectors(vectors,count):
    if not isinstance(vectors,list) or len(vectors)!=count: raise PipelineError('Invalid embedding count')
    if any(not isinstance(v,list) or not 1<=len(v)<=8192 or any(type(x) not in (int,float) or abs(x)>1e100 or not math.isfinite(x) for x in v) or not any(v) for v in vectors): raise PipelineError('Invalid embedding vector')
    if len({len(v) for v in vectors})!=1: raise PipelineError('Inconsistent embedding dimensions')
    return vectors


def cloud_identifier(name):
    return bool(re.search(r'(^|[:/.-])cloud($|[:/.-])',name.lower()))


class OllamaNative(OpenAICompatible):
    """Ollama /api/chat and /api/tags. No implicit model pulls."""
    async def discover(self):
        r=await asyncio.to_thread(self._request,'/api/tags')
        try: return [x['name'] for x in r['models'] if isinstance(x.get('name'),str)]
        except (KeyError,TypeError,AttributeError): raise PipelineError('Invalid Ollama tags response') from None
    async def installed(self):
        r=await asyncio.to_thread(self._request,'/api/tags')
        if not isinstance(r,dict) or not isinstance(r.get('models'),list): raise PipelineError('Invalid Ollama inventory')
        return [x for x in r['models'] if isinstance(x,dict) and isinstance(x.get('name'),str) and not cloud_identifier(x['name']) and not x.get('remote_host') and not x.get('remote_model')]
    async def verify_local(self):
        if cloud_identifier(self.model.model): raise Denied('Cloud model identifier blocked')
        if not (self.model.require_local_model or self.model.expected_digest): return
        name=self.model.model if ':' in self.model.model.rsplit('/',1)[-1] else self.model.model+':latest'
        match=next((x for x in await self.installed() if x['name'] in (self.model.model,name)),None)
        if match is None or type(match.get('size')) is not int or match['size']<=0: raise Denied('Model not confirmed installed locally')
        if self.model.expected_digest and match.get('digest')!=self.model.expected_digest: raise Denied('Installed model manifest digest changed')
    async def chat(self,messages,*,tools,schema,max_tokens):
        await self.verify_local()
        if tools and not self.model.tools: raise ConfigError('Tool capability disabled')
        # Translate our common tool-call envelope to Ollama's object arguments and tool_name.
        native=[]; names={}
        for message in messages:
            item={'role':message['role'],'content':message.get('content') or ''}
            if message.get('tool_calls'):
                item['tool_calls']=[]
                for call in message['tool_calls']:
                    f=call['function']; names[call['id']]=f['name']
                    item['tool_calls'].append({'type':'function','function':{'name':f['name'],'arguments':parse_json(f['arguments'])}})
            if item['role']=='tool':
                if message.get('tool_call_id') not in names: raise PipelineError('Unknown tool result reference')
                item['tool_name']=names[message['tool_call_id']]
            native.append(item)
        options={'num_predict':max_tokens,'temperature':0 if self.model.temperature is None else self.model.temperature}
        if self.model.top_p is not None: options['top_p']=self.model.top_p
        if self.model.context_tokens: options['num_ctx']=self.model.context_tokens
        payload={'model':self.model.model,'messages':native,'stream':False,'options':options}
        if tools: payload['tools']=tools
        # Some runtimes cannot constrain JSON and call tools simultaneously. Final JSON is always validated by the harness.
        if schema and self.model.structured and not tools: payload['format']=schema
        if self.model.thinking is not None: payload['think']=self.model.thinking
        if self.model.keep_alive_seconds is not None: payload['keep_alive']=self.model.keep_alive_seconds
        r=await asyncio.to_thread(self._request,'/api/chat',payload)
        if not isinstance(r,dict) or not isinstance(r.get('message'),dict) or r.get('done') is not True: raise PipelineError('Invalid Ollama response')
        if r.get('done_reason')=='length': raise PipelineError('Model output truncated')
        raw=r['message']; msg={'role':'assistant','content':raw.get('content')}
        calls=raw.get('tool_calls') or []
        if calls:
            if not isinstance(calls,list) or len(calls)>16: raise PipelineError('Invalid Ollama tool calls')
            try:
                msg['tool_calls']=[]
                for call in calls:
                    f=call['function']; args=f['arguments']
                    if not isinstance(f['name'],str) or not isinstance(args,dict): raise TypeError
                    msg['tool_calls'].append({'id':uuid.uuid4().hex,'type':'function','function':{'name':f['name'],'arguments':json.dumps(args,allow_nan=False)}})
            except (TypeError,KeyError,ValueError): raise PipelineError('Invalid Ollama tool call') from None
        return {'message':msg,'usage':{'prompt_tokens':r.get('prompt_eval_count'),'completion_tokens':r.get('eval_count')}}
    async def embed(self,texts):
        embedding_inputs(self.model,texts); await self.verify_local()
        r=await asyncio.to_thread(self._request,'/api/embed',{'model':self.model.model,'input':texts,'truncate':False})
        return checked_vectors(r.get('embeddings') if isinstance(r,dict) else None,len(texts))

def make_provider(model,timeout=None):
    timeout=model.timeout_seconds if timeout is None else timeout
    return OllamaNative(model,timeout) if model.protocol=='ollama' else OpenAICompatible(model,timeout)
