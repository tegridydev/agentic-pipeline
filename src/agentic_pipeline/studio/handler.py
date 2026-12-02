"""Central HTTP request validation, authentication and security headers."""
from __future__ import annotations
import hmac, time, threading, socket
from string import ascii_letters, digits
from ..validation_primitives import ascii_digits
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlsplit
from ..contracts import PipelineError, ConfigError, canonical, parse_json
from .assets import MAX_BODY

_HEADER_CHARS=frozenset(ascii_letters+digits+"!#$%&'*+.^_`|~-")


def header_name(value):
    return bool(value) and all(c in _HEADER_CHARS for c in value)


class Handler(BaseHTTPRequestHandler):
    server: "StudioServer"
    server_version='PipelineStudio'
    sys_version=''
    def version_string(self): return self.server_version
    def setup(self):
        super().setup()
        self.connection.settimeout(3)
        # Bound the entire request-line/header phase, not just each socket read.
        self.header_timer=threading.Timer(3,self.expire_headers)
        self.header_timer.daemon=True
        self.header_timer.start()

    def expire_headers(self):
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def finish(self):
        self.header_timer.cancel()
        super().finish()
    def log_message(self,*args): pass  # no tokens or input payloads in logs
    def parse_request(self):
        try:
            ok=super().parse_request()
        finally:
            self.header_timer.cancel()
        self.connection.settimeout(10)
        if ok and (self.request_version not in ('HTTP/1.0','HTTP/1.1') or self.requestline.split()[1].startswith('//')):
            self.json(400,{'error':'Invalid request target'}); return False
        return ok
    def send(self,status,body,ctype='application/json; charset=utf-8'):
        self.close_connection=True
        self.send_response(status); self.send_header('Connection','close'); self.send_header('Cross-Origin-Resource-Policy','same-origin'); self.send_header('X-DNS-Prefetch-Control','off'); self.send_header('Permissions-Policy','camera=(), microphone=(), geolocation=()'); self.send_header('Content-Type',ctype); self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Referrer-Policy','no-referrer'); self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers(); self.wfile.write(body)
    def json(self,status,obj): self.send(status,canonical(obj).encode())
    def send_error(self,code,message=None,explain=None):
        # Base handler errors must not reflect attacker-controlled request text.
        self.json(code,{'error':'Invalid or unsupported HTTP request'})
    def read_body(self,size):
        # read1 returns after at most one underlying read, so a slow sender cannot
        # keep a request slot indefinitely by trickling bytes below socket timeout.
        deadline=time.monotonic()+10
        body=bytearray()
        while len(body)<size:
            remaining=deadline-time.monotonic()
            if remaining<=0: raise TimeoutError('Request body deadline')
            self.connection.settimeout(remaining)
            chunk=self.rfile.read1(min(size-len(body),65536))
            if not chunk: break
            body.extend(chunk)
        self.connection.settimeout(10)
        return bytes(body)
    def handle_request(self):
        try:
            if self.headers.defects or any(not header_name(k) or any((ord(c)<32 and c!='\t') or ord(c)==127 for c in v) for k,v in self.headers.raw_items()): return self.json(400,{'error':'Invalid request headers'})
            if self.headers.get_all('Host')!=[self.server.origin.removeprefix('http://')]: return self.json(403,{'error':'Host rejected'})
            if not self.path.startswith('/') or self.path.startswith('//') or any(ord(c)<32 for c in self.path): return self.json(400,{'error':'Invalid request target'})
            if self.headers.get_all('Transfer-Encoding') is not None or self.headers.get_all('Expect') is not None: return self.json(400,{'error':'Unsupported request framing'})
            fetch_sites=self.headers.get_all('Sec-Fetch-Site') or []
            if fetch_sites not in ([],['same-origin'],['none']): return self.json(403,{'error':'Cross-site request rejected'})
            path=urlsplit(self.path).path
            if not path.startswith('/api/v1/'):
                if self.command!='GET' or path not in self.server.assets: return self.json(404,{'error':'Not found'})
                body,ctype=self.server.assets[path]; return self.send(200,body,ctype)
            auth=self.headers.get_all('Authorization') or []
            if len(auth)!=1 or not auth[0].isascii() or not hmac.compare_digest(auth[0],'Bearer '+self.server.token): return self.json(401,{'error':'Invalid session'})
            origins=self.headers.get_all('Origin') or []
            if origins not in ([],[self.server.origin]) or (self.command=='POST' and origins!=[self.server.origin]): return self.json(403,{'error':'Origin rejected'})
            data={}
            if self.command=='GET' and self.headers.get_all('Content-Length') not in (None,['0']): return self.json(400,{'error':'GET body prohibited'})
            if self.command=='POST':
                if len(self.headers.get_all('Content-Length') or [])!=1 or len(self.headers.get_all('Content-Type') or [])!=1 or self.headers.get_content_type()!='application/json' or not (1<=len(self.headers['Content-Length'])<=10 and ascii_digits(self.headers['Content-Length'])): return self.json(400,{'error':'JSON body required'})
                size=int(self.headers['Content-Length']);
                if not 0<=size<=MAX_BODY: return self.json(413,{'error':'Request too large'})
                raw=self.read_body(size)
                if len(raw)!=size: return self.json(400,{'error':'Incomplete request body'})
                data=parse_json(raw.decode('utf-8'))
                if not isinstance(data,dict): raise ConfigError('Object required')
            self.json(200,self.server.service.request(self.command,path[7:],data))
        except (PipelineError,ValueError,KeyError,TypeError,FileNotFoundError,RecursionError) as exc:
            self.json(400,{'error':str(exc)[:240] if isinstance(exc,PipelineError) else 'Invalid request or missing resource'})
        except (BrokenPipeError,ConnectionResetError,TimeoutError): self.close_connection=True
        except Exception: self.json(500,{'error':'Local operation failed; inspect workspace and logs'})
    do_GET=handle_request
    do_POST=handle_request

