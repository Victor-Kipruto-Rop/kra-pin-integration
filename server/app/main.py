from __future__ import annotations

import json
import logging
import secrets
import sqlite3
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from . import __version__
from .config import Settings, load_settings, validate_settings
from .fixture_authority import AuthorizationDenied, Context, FixtureAuthority
from .journal import Journal, digest, request_fingerprint
from .kra_client import KraClient, KraError, MockKraClient, PinResult
from .policy import SERVICES, key_identity, parse_scopes, valid_idempotency_key, validate_documented_payload
from .ratelimit import RateLimiter
from .schemas import PinByIdRequest, PinVerifyRequest, VerifyResponse, normalize_pin
from .security import api_key_matches

log = logging.getLogger("kra_pin")
MAX_BODY = 65_536


class BoundedRequest:
    """Limit streamed request bytes before JSON parsing; do not echo request content."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        chunks, total = [], 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > MAX_BODY:
                await JSONResponse({"detail": "Request too large"}, status_code=413)(scope, receive, send)
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        headers = dict(scope.get("headers", []))
        content_type = headers.get(b"content-type", b"").split(b";", 1)[0].strip().lower()
        if content_type != b"application/json":
            await JSONResponse({"detail": "JSON content type required"}, status_code=415)(
                scope, receive, send
            )
            return
        raw = b"".join(chunks)

        def unique_pairs(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("Duplicate JSON key")
                result[key] = value
            return result

        def invalid_constant(_):
            raise ValueError("Non-finite JSON number")

        try:
            parsed = json.loads(raw, object_pairs_hook=unique_pairs, parse_constant=invalid_constant)
            if not isinstance(parsed, dict):
                raise ValueError("Expected JSON object")
        except (ValueError, UnicodeError, RecursionError):
            await JSONResponse({"detail": "Invalid JSON object"}, status_code=422)(scope, receive, send)
            return
        delivered = False

        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": raw, "more_body": False}

        await self.app(scope, replay, send)


def protected_catalog_route(app: FastAPI):
    """The same route registration for normal dispatch and explicit synthetic tests."""
    return app.post("/v1/kra/{service_id}", tags=["kra-services"])


def create_app(
    settings: Settings | None = None,
    client=None,
    oscu_client=None,
    *,
    fixture_authority: FixtureAuthority | None = None,
    fixture_catalog=None,
) -> FastAPI:
    settings = settings or load_settings()
    validate_settings(settings)
    if fixture_catalog is not None:
        if (
            not settings.mock
            or client is not None
            or oscu_client is not None
            or fixture_authority is not None
        ):
            raise ValueError("Synthetic catalog injection requires isolated mock settings")
        # No provider client, legacy lookup, documentation endpoints or real transport
        # is instantiated on this explicit test-only application path.
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

        @app.exception_handler(404)
        @app.exception_handler(405)
        async def fixture_not_found(_request, _exc):
            return JSONResponse({"error": "not_found"}, status_code=404)

        @app.middleware("http")
        async def fixture_private_response(request: Request, call_next):
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            return response

        @protected_catalog_route(app)
        async def fixture_route(service_id: str, request: Request):
            return await fixture_catalog(service_id, request)

        return app
    limiter = RateLimiter(settings.rate_limit_per_minute)
    scopes = parse_scopes(settings.proxy_scopes_json, settings.proxy_api_keys, required=not settings.mock)
    kra = client or (MockKraClient() if settings.mock else KraClient(settings))
    # Direct OSCU is intentionally not remotely configurable. An injected synthetic
    # client is permitted in mock mode for local contract tests only.
    if oscu_client is not None and not settings.mock:
        raise ValueError("Synthetic OSCU acceptance requires mock mode")
    if fixture_authority is not None and (not settings.mock or oscu_client is None):
        raise ValueError("Durable fixture authority requires an injected synthetic OSCU client")
    oscu = oscu_client
    journal = Journal()
    journal_secret = secrets.token_bytes(32)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            await kra.aclose()
            if oscu is not None:
                await oscu.aclose()
            journal.close()

    app = FastAPI(title="KRA integration template", version=__version__, lifespan=lifespan)
    app.add_middleware(BoundedRequest)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_origins),
            allow_methods=["GET", "POST"],
            allow_headers=["X-API-Key", "Content-Type", "Idempotency-Key"],
        )

    @app.middleware("http")
    async def private_response(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    async def guard(x_api_key: str | None = Header(default=None)) -> str:
        if fixture_authority is not None:
            # The injected store rechecks the key, grant and consent atomically at dispatch.
            # Never persist the supplied credential or use it with the legacy route guards.
            if not x_api_key:
                raise HTTPException(401, "Invalid or missing X-API-Key")
            return x_api_key
        if not x_api_key or not api_key_matches(x_api_key, settings.proxy_api_keys):
            raise HTTPException(401, "Invalid or missing X-API-Key")
        identity = key_identity(x_api_key)
        if not limiter.allow(identity):
            raise HTTPException(429, "Rate limit exceeded", headers={"Retry-After": "60"})
        return identity

    def authorize(identity: str, service: str) -> None:
        if fixture_authority is not None:
            raise HTTPException(501, "Only explicitly authorized synthetic OSCU exercises are enabled")
        if (not settings.mock or scopes) and service not in scopes.get(identity, frozenset()):
            raise HTTPException(403, "Proxy key is not authorized for this service")

    def require_consent(consent: bool) -> None:
        if consent is not True:
            raise HTTPException(400, "consent must be true")

    def require_mock() -> None:
        if not settings.mock:
            raise HTTPException(
                501, "Live taxpayer access requires verified contracts and subject authorization"
            )

    def to_response(result: PinResult) -> VerifyResponse:
        return VerifyResponse(
            found=result.found,
            pin=result.pin,
            taxpayer_name=result.name,
            environment=settings.environment,
            mock=settings.mock,
            raw=None,
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": "Invalid request body or headers"})

    @app.exception_handler(KraError)
    async def kra_error_handler(_: Request, exc: KraError) -> JSONResponse:
        log.warning("kra_error code=%s status=%s", exc.code, exc.status_code)
        return JSONResponse(
            status_code=exc.status_code, content={"error": {"code": exc.code, "message": exc.message}}
        )

    @app.get("/health", tags=["meta"])
    async def health() -> dict:
        return {"status": "ok", "environment": settings.environment, "mock": settings.mock}

    @app.post("/v1/pin/verify", response_model=VerifyResponse, tags=["pin"])
    async def verify_pin(body: PinVerifyRequest, identity: str = Depends(guard)) -> VerifyResponse:
        authorize(identity, "pin-checker-by-pin")
        require_consent(body.consent)
        require_mock()
        try:
            pin = normalize_pin(body.pin, settings.strict_pin_format)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return to_response(await kra.check_pin(pin))

    @app.post("/v1/pin/verify-by-id", response_model=VerifyResponse, tags=["pin"])
    async def verify_by_id(body: PinByIdRequest, identity: str = Depends(guard)) -> VerifyResponse:
        authorize(identity, "pin-checker-by-id")
        require_consent(body.consent)
        require_mock()
        return to_response(await kra.check_pin_by_id(body.taxpayer_id, body.taxpayer_type.upper()))

    @protected_catalog_route(app)
    async def invoke_kra_service(
        service_id: str,
        body: dict,
        identity: str = Depends(guard),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> dict:
        if service_id not in SERVICES:
            raise HTTPException(404, "Unknown KRA service")
        authorize(identity, service_id)
        require_consent(body.get("consent"))
        payload = body.get("payload")
        if not isinstance(payload, dict) or set(body) != {"consent", "payload"}:
            raise HTTPException(422, "Expected only consent and a JSON object payload")
        if SERVICES[service_id] and not valid_idempotency_key(idempotency_key):
            raise HTTPException(400, "Valid Idempotency-Key (16-128 characters) is required")
        if not validate_documented_payload(service_id, payload):
            raise HTTPException(422, "Payload does not match the documented request shape")
        if settings.mock:
            raise HTTPException(501, "No fabricated mock response for this catalog operation")
        if service_id != "authorization":
            raise HTTPException(
                501, "Verified response contract, subject authority and release gates required"
            )
        # Only sandbox OAuth metadata is available when explicitly scoped. No token disclosed.
        return await kra.invoke_catalog_service(service_id, payload)

    @app.post("/v1/etims/oscu/{operation_id}", tags=["etims-oscu"])
    async def invoke_direct_oscu(
        operation_id: str,
        body: dict,
        identity: str = Depends(guard),
        x_etims_tin: str | None = Header(default=None, alias="X-ETIMS-TIN"),
        x_etims_bhf_id: str | None = Header(default=None, alias="X-ETIMS-BHF-ID"),
        x_etims_cmc_key: str | None = Header(default=None, alias="X-ETIMS-CMC-KEY"),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        fixture_device: str | None = Header(default=None, alias="X-Fixture-Device"),
        fixture_purpose: str | None = Header(default=None, alias="X-Fixture-Purpose"),
    ) -> dict:
        if oscu is None:
            raise HTTPException(501, "Direct OSCU requires verified contracts and tenant authorization")
        if fixture_authority is None:
            authorize(identity, "etims-oscu-integrator-automated-testing")
        require_consent(body.get("consent"))
        payload = body.get("payload")
        if not isinstance(payload, dict) or set(body) != {"consent", "payload"}:
            raise HTTPException(422, "payload must be a JSON object")
        operation = oscu.operation(operation_id)
        if operation is None:
            raise HTTPException(404, "Unknown direct OSCU operation")
        if operation.get("mutates") and not valid_idempotency_key(idempotency_key):
            raise HTTPException(400, "Valid Idempotency-Key (16-128 characters) is required")
        context = {"tin": x_etims_tin or "", "bhfId": x_etims_bhf_id or "", "cmcKey": x_etims_cmc_key or ""}
        if fixture_authority is not None:
            # Never treat caller-provided device/branch identifiers or consent=true as proof.
            # The store requires a pre-provisioned, exact synthetic grant and consent.
            try:
                if not x_etims_cmc_key or not x_etims_cmc_key.startswith("fixture-"):
                    raise ValueError("Synthetic context required")
                dispatch = await run_in_threadpool(
                    fixture_authority.dispatch,
                    identity,
                    "oscu:" + operation_id,
                    Context(x_etims_tin or "", x_etims_bhf_id or "", fixture_device or ""),
                    fixture_purpose or "",
                    {"payload": payload, "context": context},
                    idempotency_key,
                )
            except AuthorizationDenied:
                raise HTTPException(401, "Invalid or revoked credential") from None
            except sqlite3.Error:
                raise HTTPException(503, "Authorization state unavailable") from None
            except ValueError:
                raise HTTPException(422, "Invalid synthetic request context") from None
            if dispatch.state == "denied":
                raise HTTPException(403, "Subject, operation or consent not authorized")
            if dispatch.state == "rate-limited":
                raise HTTPException(429, "Rate limit exceeded", headers={"Retry-After": "60"})
            if dispatch.state in {"completed", "reconciled-applied"}:
                return {"operation": operation_id, "mock": True, "replayed": True}
            if dispatch.state not in {"authorized", "reserved"}:
                raise HTTPException(409, "Operation already reserved or outcome unresolved; do not resubmit")
            try:
                result = await oscu.invoke(operation_id, payload, context)
                # A nonempty object or HTTP success alone does not establish an outcome.
                # Strict acceptance consumes only the explicitly synthetic result contract.
                if result != {"operation": operation_id, "mock": True, "outcome": "fixture-accepted"}:
                    raise KraError(502, "oscu_outcome_unknown", "Unconfirmed synthetic outcome")
            except BaseException:
                if dispatch.state == "reserved":
                    await run_in_threadpool(fixture_authority.finish, dispatch, "unknown")
                raise
            if dispatch.state == "reserved":
                try:
                    await run_in_threadpool(fixture_authority.finish, dispatch, "completed")
                except (AuthorizationDenied, sqlite3.Error):
                    raise HTTPException(503, "Outcome unresolved; do not resubmit") from None
            return result
        if not idempotency_key:
            return await oscu.invoke(operation_id, payload, context)
        if not valid_idempotency_key(idempotency_key):
            raise HTTPException(400, "Invalid Idempotency-Key")
        key = digest(journal_secret, ["oscu", identity, operation_id, idempotency_key])
        fingerprint = request_fingerprint(journal_secret, payload, context)
        state = journal.reserve(key, fingerprint)
        if state == "conflict":
            raise HTTPException(409, "Idempotency-Key reused with different payload or context")
        if state == "completed":
            return {"operation": operation_id, "environment": "sandbox", "mock": True, "replayed": True}
        if state != "reserved":
            raise HTTPException(409, "Previous outcome unresolved; do not resubmit")
        try:
            result = await oscu.invoke(operation_id, payload, context)
        except BaseException:
            journal.finish(key, fingerprint, "unknown")
            raise
        journal.finish(key, fingerprint, "completed")
        return result

    return app
