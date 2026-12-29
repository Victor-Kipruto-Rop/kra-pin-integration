"""Direct eTIMS OSCU sandbox client. Never use this module in browser code."""

from __future__ import annotations

import json
import re
import time
from threading import Lock
from pathlib import Path
from typing import Any

import httpx

TOKEN_URL = "https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials"
API_BASE = "https://sbx.kra.go.ke/etims-oscu/api/v1"


def _token_fixture(raw: bytes) -> tuple[str, int]:
    """Validate bounded synthetic token evidence without guessing a lifetime."""
    if not 0 < len(raw) <= 16_384:
        raise ValueError("invalid token response size")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate token response member")
            result[key] = value
        return result

    def reject_constant(_value):
        raise ValueError("invalid token response number")

    body = json.loads(
        raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=reject_constant
    )
    if not isinstance(body, dict):
        raise ValueError("invalid token response shape")
    token, ttl = body.get("access_token"), body.get("expires_in")
    if (
        not isinstance(token, str)
        or not 1 <= len(token) <= 4096
        or not re.fullmatch(r"[A-Za-z0-9._~+/\-]+=*", token)
    ):
        raise ValueError("invalid token response value")
    if isinstance(ttl, str) and re.fullmatch(r"[1-9][0-9]{0,4}", ttl):
        ttl = int(ttl)
    if type(ttl) is not int or not 1 <= ttl <= 86_400:
        raise ValueError("invalid synthetic token expiry")
    return token, ttl


class OscuError(RuntimeError):
    def __init__(self, code: str, message: str, *, outcome_unknown: bool = False):
        super().__init__(message)
        self.code = code
        self.outcome_unknown = outcome_unknown


class DirectOscuClient:
    def __init__(
        self,
        consumer_key: str,
        consumer_secret: str,
        app_id: str,
        *,
        timeout: float = 20.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not isinstance(transport, httpx.MockTransport):
            raise ValueError("Explicit synthetic OSCU transport required")
        if not all((consumer_key, consumer_secret, app_id)):
            raise ValueError("OSCU consumer credentials and app ID are required")
        if timeout <= 0:
            raise ValueError("timeout must be greater than zero")
        self._key, self._secret, self._app_id = consumer_key, consumer_secret, app_id
        self._http = httpx.Client(
            timeout=timeout,
            transport=transport,
            trust_env=False,
            follow_redirects=False,
        )
        manifest = json.loads(
            (Path(__file__).with_name("etims_oscu_endpoints.json")).read_text()
        )
        self._operations = {item["id"]: item for item in manifest["operations"]}
        self._token: tuple[str, float] | None = None
        self._token_lock = Lock()

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "DirectOscuClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _access_token(self) -> tuple[str, float]:
        with self._token_lock:
            if self._token and self._token[1] > time.monotonic() + 60:
                return self._token
            self._token = None
            issued_at = time.monotonic()
            try:
                response = self._http.get(TOKEN_URL, auth=(self._key, self._secret))
                if response.status_code != 200:
                    raise ValueError("invalid synthetic token status")
                token, ttl = _token_fixture(response.content)
                if issued_at + ttl <= time.monotonic():
                    raise ValueError("synthetic token expired before use")
                self._token = (token, issued_at + ttl)
                return self._token
            except (
                httpx.HTTPError,
                ValueError,
                TypeError,
                AttributeError,
                RecursionError,
            ) as exc:
                raise OscuError(
                    "oscu_auth_failed",
                    "Could not obtain a valid synthetic OSCU access token",
                ) from exc

    def invoke(
        self,
        operation_id: str,
        payload: dict[str, Any],
        tenant_context: dict[str, str],
        *,
        confirm_mutation: bool = False,
    ) -> Any:
        operation = self._operations.get(operation_id)
        if operation is None:
            raise ValueError("Unknown OSCU operation ID")
        if not isinstance(payload, dict):
            raise ValueError("payload must be a JSON object")
        if operation["mutates"] and not confirm_mutation:
            raise ValueError(
                "This operation may mutate KRA state; pass confirm_mutation=True after approval"
            )
        headers = {
            "apigee_app_id": self._app_id,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        for name in operation["headers"]:
            if name == "apigee_app_id":
                continue
            value = tenant_context.get(name)
            if not value:
                raise ValueError(f"Missing required OSCU context: {name}")
            headers[name] = value
        issued = self._access_token()
        headers["Authorization"] = f"Bearer {issued[0]}"
        try:
            response = self._http.post(
                f"{API_BASE}{operation['path']}", json=payload, headers=headers
            )
        except httpx.TimeoutException as exc:
            raise OscuError(
                "oscu_outcome_unknown" if operation["mutates"] else "oscu_timeout",
                "KRA OSCU request timed out; reconcile the operation before resubmitting"
                if operation["mutates"]
                else "KRA OSCU request timed out",
                outcome_unknown=bool(operation["mutates"]),
            ) from exc
        except httpx.HTTPError as exc:
            if operation["mutates"]:
                raise OscuError(
                    "oscu_outcome_unknown",
                    "KRA OSCU request outcome is unknown; reconcile before resubmitting",
                    outcome_unknown=True,
                ) from exc
            raise OscuError(
                "oscu_upstream_unreachable", "Could not reach KRA OSCU"
            ) from exc
        if response.status_code == 401:
            with self._token_lock:
                if self._token is issued:
                    self._token = None
        if not 200 <= response.status_code < 300 and operation["mutates"]:
            raise OscuError(
                "oscu_outcome_unknown",
                "KRA OSCU returned a server error; reconcile before resubmitting",
                outcome_unknown=True,
            )
        if not 200 <= response.status_code < 300:
            raise OscuError(
                "oscu_request_rejected",
                f"KRA OSCU rejected the request (HTTP {response.status_code})",
            )
        if not response.content or len(response.content) > 65536:
            raise OscuError(
                "oscu_outcome_unknown"
                if operation["mutates"]
                else "oscu_invalid_response",
                "Unconfirmed OSCU response",
                outcome_unknown=bool(operation["mutates"]),
            )
        try:
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("Expected synthetic response object")
            return data
        except (ValueError, RecursionError) as exc:
            if operation["mutates"]:
                raise OscuError(
                    "oscu_outcome_unknown",
                    "KRA OSCU returned an invalid response; reconcile before resubmitting",
                    outcome_unknown=True,
                ) from exc
            raise OscuError(
                "oscu_invalid_response", "KRA OSCU returned a non-JSON response"
            ) from exc
