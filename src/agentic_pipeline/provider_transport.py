"""Bounded HTTP transport with absolute deadlines and cancellable sockets.

Only trusted Model configuration selects the endpoint. External DNS is resolved
once and checked by the caller; TLS still validates the original host. The
bounded daemon workers avoid asyncio's default executor shutdown waiting on an
uninterruptible OS DNS resolver. A cancelled lookup never proceeds to connect.
"""
from __future__ import annotations

import asyncio
import http.client
import socket
import ssl
import threading
import time
from typing import Callable, Any
from urllib.parse import urlsplit
from .contracts import Denied, PipelineError, TransientError, ConfigError, parse_json

_MAX_RESPONSE = 4_000_000
_WORKERS = threading.BoundedSemaphore(32)


class RequestDeadline:
    def __init__(self, timeout: float):
        self.end = time.monotonic() + timeout
        self.lock = threading.Lock()
        self.socket: socket.socket | None = None
        self.cancelled = False
        self.timer = threading.Timer(timeout, self.cancel)
        self.timer.daemon = True
        self.timer.start()

    def remaining(self) -> float:
        remaining = self.end - time.monotonic()
        if self.cancelled or remaining <= 0:
            raise TransientError('Provider request deadline exceeded')
        return remaining

    @staticmethod
    def _abort(sock: socket.socket) -> None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        sock.close()

    def attach(self, sock: socket.socket) -> None:
        with self.lock:
            if self.cancelled:
                self._abort(sock)
                raise TransientError('Provider request deadline exceeded')
            self.socket = sock
            sock.settimeout(self.remaining())

    def cancel(self) -> None:
        with self.lock:
            self.cancelled = True
            if self.socket is not None:
                self._abort(self.socket)
                self.socket = None

    def close(self) -> None:
        self.timer.cancel()
        self.cancel()


async def request_async(call: Callable[..., Any], timeout: float, *args: Any) -> Any:
    """Cancel network I/O on timeout/cancellation; bound even stalled DNS workers."""
    if not _WORKERS.acquire(blocking=False):
        raise TransientError('Provider transport concurrency limit')
    loop = asyncio.get_running_loop()
    future = loop.create_future()
    deadline = RequestDeadline(timeout)

    def deliver(result, error):
        if future.done():
            return
        if error is not None:
            future.set_exception(error)
        else:
            future.set_result(result)

    def work():
        result = error = None
        try:
            result = call(*args, deadline=deadline)
        except BaseException as exc:
            error = exc
        finally:
            deadline.close()
            _WORKERS.release()
        try:
            loop.call_soon_threadsafe(deliver, result, error)
        except RuntimeError:
            pass  # The owning event loop has already closed.

    try:
        threading.Thread(target=work, daemon=True, name='pipeline-provider').start()
    except BaseException:
        deadline.close()
        _WORKERS.release()
        raise
    try:
        async with asyncio.timeout(timeout):
            return await future
    except TimeoutError:
        raise TransientError('Provider request deadline exceeded') from None
    finally:
        if not future.done():
            future.cancel()
        deadline.cancel()


def request_json(endpoint: str, path: str, body: bytes | None, headers: dict,
                 external: bool, public_ip: Callable[[str], bool], deadline: RequestDeadline) -> Any:
    import ipaddress
    u = urlsplit(endpoint)
    host = u.hostname
    port = u.port or (443 if u.scheme == 'https' else 80)
    deadline.remaining()
    if external:
        try:
            addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            raise TransientError('Provider DNS failure') from None
        deadline.remaining()
        if not addresses or any(not public_ip(a[4][0]) or (a[0] == socket.AF_INET6 and a[4][3] != 0) for a in addresses):
            raise Denied('Non-public DNS address blocked')
        family, kind, proto, _, address = addresses[0]
    else:
        ip = ipaddress.ip_address(host)
        if not ip.is_loopback or getattr(ip, 'scope_id', None):
            raise Denied('Local providers require literal loopback IP')
        family = socket.AF_INET6 if ip.version == 6 else socket.AF_INET
        kind, proto = socket.SOCK_STREAM, 0
        address = (str(ip), port, 0, 0) if ip.version == 6 else (str(ip), port)

    context = ssl.create_default_context() if u.scheme == 'https' else None

    class PinnedConnection(http.client.HTTPConnection):
        def connect(self):
            sock = socket.socket(family, kind, proto)
            try:
                deadline.attach(sock)
                sock.connect(address)
                if context is not None:
                    sock = context.wrap_socket(sock, server_hostname=host, do_handshake_on_connect=False)
                    deadline.attach(sock)
                    sock.do_handshake()
                self.sock = sock
            except BaseException:
                sock.close()
                raise

    conn = PinnedConnection(host, port, timeout=deadline.remaining())
    try:
        conn.request('POST' if body is not None else 'GET', u.path.rstrip('/')+path, body=body, headers=headers)
        with conn.getresponse() as response:
            if response.status in (429, 500, 502, 503, 504):
                raise TransientError(f'Provider HTTP {response.status}')
            if response.status != 200:
                raise PipelineError(f'Provider HTTP {response.status}')
            raw = response.read(_MAX_RESPONSE + 1)
            deadline.remaining()
            if len(raw) > _MAX_RESPONSE:
                raise PipelineError('Provider response too large')
            # http.client.read(n) can return a truncated declared-length body
            # without raising IncompleteRead. Never accept it as complete JSON.
            if response.length not in (None, 0):
                raise PipelineError('Incomplete provider response')
        try:
            return parse_json(raw.decode('utf-8'))
        except (ValueError, UnicodeError, ConfigError):
            raise PipelineError('Invalid provider JSON') from None
    except (OSError, http.client.HTTPException):
        if deadline.cancelled or time.monotonic() >= deadline.end:
            raise TransientError('Provider request deadline exceeded') from None
        raise TransientError('Provider connection failure') from None
    finally:
        conn.close()
