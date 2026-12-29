"""Fail-closed application policy for the unverified KRA integration template."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

CATALOG = json.loads(Path(__file__).with_name("catalog.json").read_text(encoding="utf-8"))
SERVICES = {entry["id"]: entry["mutating"] for entry in CATALOG["services"]}


def key_identity(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def parse_scopes(raw: str, keys: tuple[str, ...], *, required: bool) -> dict[str, frozenset[str]]:
    """Reject typoed scopes, unknown identities and incomplete live grants at startup."""
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Proxy scopes must be a JSON object")
    known = {key_identity(key) for key in keys}
    output = {}
    for identity, scopes in value.items():
        if (
            identity not in known
            or not isinstance(scopes, list)
            or any(not isinstance(s, str) or s not in SERVICES for s in scopes)
            or len(scopes) != len(set(scopes))
        ):
            raise ValueError("Proxy scopes contain an unknown identity, invalid or duplicate service")
        output[identity] = frozenset(scopes)
    if required and set(output) != known:
        raise ValueError("Every configured proxy key needs an explicit scope grant in non-mock mode")
    return output


def valid_idempotency_key(value: str | None) -> bool:
    return bool(value and re.fullmatch(r"[A-Za-z0-9._:-]{16,128}", value))


def validate_documented_payload(service: str, payload: dict) -> bool:
    """Validate only the two request shapes provided in the repository, not guessed contracts."""
    if service == "fetch-taxpayer-obligations":
        v = payload.get("taxPayerPin")
        return (
            set(payload) == {"taxPayerPin"}
            and isinstance(v, str)
            and bool(re.fullmatch(r"[A-Za-z0-9]{1,20}", v))
        )
    if service == "vat-exemption-checker":
        v = payload.get("VatExemptionCertificateNo")
        return set(payload) == {"VatExemptionCertificateNo"} and isinstance(v, str) and bool(v.strip())
    if service == "authorization":
        return not payload
    return True
