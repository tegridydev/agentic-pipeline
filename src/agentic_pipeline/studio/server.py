"""Loopback-only HTTP server and lifecycle."""
from __future__ import annotations
import secrets, threading, webbrowser
from http.server import ThreadingHTTPServer
from ..contracts import PipelineError
from .assets import ASSETS, ASSET_FILES
from .handler import Handler
from .service import StudioService

class StudioServer(ThreadingHTTPServer):
    # Drain accepted HTTP requests on normal shutdown before disposing services.
    daemon_threads=False
    request_queue_size=64
    def __init__(self,root,port=0):
        self.service=StudioService(root); self.token=secrets.token_urlsafe(32); self.slots=threading.BoundedSemaphore(32)
        super().__init__(('127.0.0.1',port),Handler)
        self.origin=f'http://127.0.0.1:{self.server_port}'
        self.assets={path:((ASSETS/name).read_bytes(),ctype) for path,(name,ctype) in ASSET_FILES.items()}
    def process_request(self,request,address):
        if not self.slots.acquire(blocking=False):
            # Explicit overload response rather than silent disconnect. A local
            # process can still deny service; bounded resources remain essential.
            try:
                request.settimeout(.1)
                request.sendall(b'HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\nContent-Length: 0\r\nRetry-After: 1\r\n\r\n')
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        try: super().process_request(request,address)
        except BaseException: self.slots.release(); raise
    def process_request_thread(self,*args):
        try: super().process_request_thread(*args)
        finally: self.slots.release()
    def server_close(self):
        self.service.closing.set()
        self.service.worker_stop.set()
        try:
            super().server_close()
            # The worker stops claiming new attempts, but an existing job is
            # allowed to finish. Keep its inference runtime available until then.
            for thread in (self.service.thread,self.service.worker_thread):
                if thread and thread.is_alive():
                    print('Closing Studio: waiting for active work to finish ...',flush=True)
                    thread.join()
        finally:
            self.service.managed.close()


def launch(root,port=0,open_browser=True):
    with StudioServer(root,port) as server:
        url=server.origin+'/'
        try: start_managed=server.service.preferences()['start_managed']
        except (PipelineError,OSError,ValueError): start_managed=False; print('Invalid Studio preferences; automatic local AI startup disabled.',flush=True)
        if start_managed and server.service.managed.status()['installed']:
            try: server.service.managed.start(restart=True)
            except (PipelineError,OSError,ValueError) as exc:
                print('Installed local AI could not restart; use Connections to repair or restart.',flush=True)
        print('Workspace ready · Python '+server.service.setup_report['python']+' · SQLite '+server.service.setup_report['sqlite'],flush=True)
        for item in server.service.setup_report['checks']:
            if item['status'] in ('optional','warning'): print(('Security warning: ' if item['status']=='warning' else 'Optional: ')+item['name']+' — '+item['detail'],flush=True)
        print('Local Studio: '+url,flush=True)
        print('Session key (paste into the local Studio sign-in form): '+server.token,flush=True)
        if open_browser:
            try: opened=webbrowser.open(url)
            except (OSError,webbrowser.Error): opened=False
            if not opened: print('Open the Local Studio URL above in your browser.',flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
    return 0
