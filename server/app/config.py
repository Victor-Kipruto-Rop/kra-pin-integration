"""Runtime configuration, read from environment variables."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass

from .policy import parse_scopes

SANDBOX_URL = "https://sbx.kra.go.ke"
PRODUCTION_URL = "https://api.kra.go.ke"
ENVIRONMENTS = ("sandbox", "production")


class ConfigError(RuntimeError):
    """Raised at startup when the configuration is unsafe or incomplete."""


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    value = raw.strip().lower()
    if value not in {"true", "false"}:
        raise ConfigError(f"{name} must be true or false")
    return value == "true"


def _env_list(name: str) -> tuple[str, ...]:
    raw = os.environ.get(name, "")
    return tuple(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    environment: str = "sandbox"
    pin_key: str = ""
    pin_secret: str = ""
    pin_by_id_key: str = ""
    pin_by_id_secret: str = ""
    mock: bool = False
    timeout_seconds: float = 15.0
    strict_pin_format: bool = False
    include_raw: bool = False
    require_consent: bool = True
    rate_limit_per_minute: int = 30
    proxy_api_keys: tuple[str, ...] = ()
    proxy_scopes_json: str = "{}"
    allow_unauthenticated: bool = False
    cors_origins: tuple[str, ...] = ()
    etims_oscu_enabled: bool = False
    etims_oscu_consumer_key: str = ""
    etims_oscu_consumer_secret: str = ""
    etims_oscu_app_id: str = ""

    @property
    def base_url(self) -> str:
        return PRODUCTION_URL if self.environment == "production" else SANDBOX_URL

    @property
    def by_id_credentials(self) -> tuple[str, str]:
        """PIN-by-ID credentials, falling back to the PIN-checker app's keys."""
        if self.pin_by_id_key and self.pin_by_id_secret:
            return self.pin_by_id_key, self.pin_by_id_secret
        return self.pin_key, self.pin_secret


def load_settings() -> Settings:
    environment = os.environ.get("KRA_ENVIRONMENT", "sandbox").strip().lower()
    return Settings(
        environment=environment,
        pin_key=os.environ.get("KRA_PIN_CONSUMER_KEY", ""),
        pin_secret=os.environ.get("KRA_PIN_CONSUMER_SECRET", ""),
        pin_by_id_key=os.environ.get("KRA_PIN_BY_ID_CONSUMER_KEY", ""),
        pin_by_id_secret=os.environ.get("KRA_PIN_BY_ID_CONSUMER_SECRET", ""),
        mock=_env_bool("KRA_MOCK", False),
        timeout_seconds=float(os.environ.get("KRA_TIMEOUT_SECONDS", "15")),
        # Sandbox sample data may not follow the production PIN shape, so strict
        # format checking defaults to on only in production.
        strict_pin_format=_env_bool("STRICT_PIN_FORMAT", environment == "production"),
        include_raw=_env_bool("INCLUDE_RAW_RESPONSE", False),
        require_consent=_env_bool("REQUIRE_CONSENT", True),
        rate_limit_per_minute=int(os.environ.get("RATE_LIMIT_PER_MINUTE", "30")),
        proxy_api_keys=_env_list("PROXY_API_KEYS"),
        proxy_scopes_json=os.environ.get("PROXY_API_KEY_SCOPES_JSON", "{}"),
        allow_unauthenticated=_env_bool("ALLOW_UNAUTHENTICATED", False),
        cors_origins=_env_list("CORS_ORIGINS"),
        etims_oscu_enabled=_env_bool("ETIMS_OSCU_ENABLED", False),
        etims_oscu_consumer_key=os.environ.get("ETIMS_OSCU_CONSUMER_KEY", ""),
        etims_oscu_consumer_secret=os.environ.get("ETIMS_OSCU_CONSUMER_SECRET", ""),
        etims_oscu_app_id=os.environ.get("ETIMS_OSCU_APP_ID", ""),
    )


def validate_settings(s: Settings) -> None:
    problems: list[str] = []
    if s.environment not in ENVIRONMENTS:
        problems.append(f"KRA_ENVIRONMENT must be one of {ENVIRONMENTS}")
    if s.environment == "production":
        problems.append(
            "Production is gated until KRA contracts, authorization and release approval are verified"
        )
    if not s.require_consent or s.include_raw or s.rate_limit_per_minute <= 0:
        problems.append("Consent, response minimization and positive rate limiting are mandatory")
    if not math.isfinite(s.timeout_seconds) or not 0 < s.timeout_seconds <= 60:
        problems.append("KRA_TIMEOUT_SECONDS must be finite and between 0 and 60")
    if s.allow_unauthenticated:
        problems.append("Unauthenticated mode is not supported")
    if s.etims_oscu_enabled:
        problems.append("Direct OSCU live traffic is gated until verified contracts and tenant authority")
    try:
        parse_scopes(s.proxy_scopes_json, s.proxy_api_keys, required=not s.mock)
    except ValueError:
        problems.append("Invalid PROXY_API_KEY_SCOPES_JSON")
    if not s.mock and not (s.pin_key and s.pin_secret):
        problems.append(
            "KRA_PIN_CONSUMER_KEY and KRA_PIN_CONSUMER_SECRET are required "
            "(or set KRA_MOCK=true for a local trial without credentials)"
        )
    if not s.proxy_api_keys or len(set(s.proxy_api_keys)) != len(s.proxy_api_keys):
        problems.append("Unique proxy API keys are required")
    if not s.mock and any(len(key.encode()) < 32 for key in s.proxy_api_keys):
        problems.append("Non-mock proxy API keys require at least 32 bytes")
    if problems:
        raise ConfigError("; ".join(problems))
