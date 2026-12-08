"""Temporary release entrypoint; default sealed, no remote phase controls."""

import hmac
import importlib
import json
import os
import re


HEALTH_PATH = "/__noie_release_health"
TOKEN_HEADER = b"x-noie-release-canary"


class OperationsGate:
    def __init__(self, environ=None, application=None):
        config = os.environ if environ is None else environ
        self.phase = config.get("NOIE_RELEASE_PHASE", "sealed")
        if self.phase not in {"sealed", "canary"}:
            raise RuntimeError("invalid_release_phase")
        self.application = None
        self.token = b""
        self.active = 0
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
            self.application = application or importlib.import_module("main").app

    def emit(self, event):
        # Aggregate lifecycle only; no headers, paths, identities, bodies or errors.
        try:
            print(json.dumps({"scope": "noie_release", "event": event,
                              "phase": self.phase, "active": self.active}), flush=True)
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
