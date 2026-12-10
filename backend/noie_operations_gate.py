"""Temporary release entrypoint; default sealed, no remote phase controls."""

import functools
import hmac
import importlib
import inspect
import json
import os
import re
import threading
from urllib.parse import urlsplit


HEALTH_PATH = "/__noie_release_health"
TOKEN_HEADER = b"x-noie-release-canary"
_observer = None
_observer_lock = threading.Lock()


class _TransportObservation:
    """Count all HTTPX dispatch attempts, not just known model-provider hosts."""

    def __init__(self, auth_origin):
        import httpx

        sync = httpx.Client._send_single_request
        asynchronous = httpx.AsyncClient._send_single_request
        # The hash-locked 0.28.1 per-hop boundary includes redirects and retries.
        if (httpx.__version__ != "0.28.1"
                or tuple(inspect.signature(sync).parameters) != ("self", "request")
                or tuple(inspect.signature(asynchronous).parameters) != ("self", "request")
                or sync.__module__ != "httpx._client"
                or asynchronous.__module__ != "httpx._client"
                or inspect.iscoroutinefunction(sync)
                or not inspect.iscoroutinefunction(asynchronous)):
            raise RuntimeError("transport_observation_boundary_changed")
        self.httpx = httpx
        self.auth_origin = auth_origin
        self.lock = threading.Lock()
        self.total = self.auth_reads = self.non_auth = self.inflight = 0
        self.sync_count = self.async_count = 0

        @functools.wraps(sync)
        def observed_sync(client, request):
            self.begin(request, False)
            try:
                return sync(client, request)
            finally:
                self.finish()

        @functools.wraps(asynchronous)
        async def observed_async(client, request):
            self.begin(request, True)
            try:
                return await asynchronous(client, request)
            finally:
                self.finish()

        self.sync_hook, self.async_hook = observed_sync, observed_async
        httpx.Client._send_single_request = observed_sync
        httpx.AsyncClient._send_single_request = observed_async

    def snapshot(self):
        with self.lock:
            return {
                "httpx_attempts": self.total,
                "auth_read_attempts": self.auth_reads,
                "non_auth_httpx_attempts": self.non_auth,
                "sync_attempts": self.sync_count,
                "async_attempts": self.async_count,
                "httpx_inflight": self.inflight,
                "observer_intact": (
                    self.httpx.Client._send_single_request is self.sync_hook
                    and self.httpx.AsyncClient._send_single_request is self.async_hook),
            }

    def emit(self, event):
        try:
            print(json.dumps({"scope": "noie_release_transport", "event": event,
                              **self.snapshot()}), flush=True)
        except OSError:
            pass  # Missing telemetry is HOLD in the external Canary verifier.

    def begin(self, request, asynchronous):
        url = request.url
        auth_read = (
            request.method == "GET" and not url.userinfo and not url.query
            and (url.scheme, url.host, 443 if url.port is None else url.port) == self.auth_origin
            and url.path in {"/auth/v1/.well-known/jwks.json", "/auth/v1/user"})
        with self.lock:
            self.total += 1
            self.auth_reads += int(auth_read)
            self.non_auth += int(not auth_read)
            self.inflight += 1
            self.async_count += int(asynchronous)
            self.sync_count += int(not asynchronous)
        self.emit("dispatch_started")

    def finish(self):
        with self.lock:
            self.inflight -= 1
        self.emit("dispatch_finished")


def _observe_transport(config):
    global _observer
    auth = urlsplit(config.get("SUPABASE_URL", "").strip().rstrip("/"))
    if (auth.scheme != "https" or not auth.hostname or auth.username or auth.password
            or auth.path or auth.query or auth.fragment):
        raise RuntimeError("transport_observation_auth_origin_required")
    origin = (auth.scheme, auth.hostname, 443 if auth.port is None else auth.port)
    with _observer_lock:
        if _observer is None:
            _observer = _TransportObservation(origin)
        elif _observer.auth_origin != origin or not _observer.snapshot()["observer_intact"]:
            raise RuntimeError("transport_observation_changed")
        return _observer


class OperationsGate:
    def __init__(self, environ=None, application=None):
        config = os.environ if environ is None else environ
        self.phase = config.get("NOIE_RELEASE_PHASE", "sealed")
        if self.phase not in {"sealed", "canary"}:
            raise RuntimeError("invalid_release_phase")
        self.application = None
        self.token = b""
        self.active = 0
        self.observer = None
        if self.phase == "canary":
            token = config.get("NOIE_RELEASE_CANARY_TOKEN", "")
            if not re.fullmatch(r"[0-9a-f]{64}", token):
                raise RuntimeError("canary_secret_required")
            if config.get("NOIE_MODEL_CALLS_DISABLED") != "1":
                raise RuntimeError("model_block_required")
            if config.get("NOIE_AUTH_ENABLED") != "1":
                raise RuntimeError("existing_auth_required")
            if config.get("NOIE_RUNTIME_ENV", "legacy") != "legacy":
                raise RuntimeError("operating_runtime_required")
            self.token = token.encode("ascii")
            # Install before main/client initialization; include startup and tails.
            self.observer = _observe_transport(config)
            self.application = application or importlib.import_module("main").app
            if not self.observer.snapshot()["observer_intact"]:
                raise RuntimeError("transport_observation_changed")

    def emit(self, event):
        # Aggregate lifecycle/transport only; never headers, URLs, identities or bodies.
        payload = {"scope": "noie_release", "event": event,
                   "phase": self.phase, "active": self.active}
        if self.observer is not None:
            payload["transport"] = self.observer.snapshot()
        try:
            print(json.dumps(payload), flush=True)
        except OSError:
            pass

    @staticmethod
    async def reply(scope, send, status, body):
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"),
                                (b"cache-control", b"no-store")]})
        await send({"type": "http.response.body",
                    "body": b"" if scope.get("method") == "HEAD" else body})

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            if self.application is not None:
                async def observe(message):
                    if message["type"] == "lifespan.startup.complete":
                        self.emit("startup_complete")
                    elif message["type"] == "lifespan.shutdown.complete":
                        if self.active:
                            raise RuntimeError("requests_not_drained")
                        self.emit("shutdown_complete")
                    await send(message)
                return await self.application(scope, receive, observe)
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    self.emit("startup_complete")
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    self.emit("shutdown_complete")
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        if scope["type"] not in {"http", "websocket"}:
            raise RuntimeError("unsupported_asgi_scope")
        if (scope["type"] == "http" and scope.get("path") == HEALTH_PATH
                and scope.get("method") in {"GET", "HEAD"}):
            return await self.reply(scope, send, 200, b'{"release_gate":"ready"}')
        headers = scope.get("headers", [])
        supplied = [v for k, v in headers if k.lower() == TOKEN_HEADER]
        authorized = (self.phase == "canary" and len(supplied) == 1
                      and len(supplied[0]) == 64
                      and hmac.compare_digest(supplied[0], self.token))
        if self.observer is not None and not self.observer.snapshot()["observer_intact"]:
            authorized = False
            self.emit("transport_observation_invalid")
        if not authorized:
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 1013})
            return await self.reply(scope, send, 503, b'{"detail":"Temporarily unavailable"}')
        forwarded = dict(scope)
        forwarded["headers"] = [(k, v) for k, v in headers if k.lower() != TOKEN_HEADER]
        self.active += 1
        event = "request_returned"
        try:
            # Original application still verifies user authentication/ownership.
            # Await the entire ASGI call, including response background tasks.
            await self.application(forwarded, receive, send)
        except BaseException:
            event = "request_failed"
            raise
        finally:
            self.active -= 1
            self.emit(event)


app = OperationsGate()
