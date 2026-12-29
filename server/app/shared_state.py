"""Redis-backed digest-only state, exercised only in isolated synthetic acceptance.

Unlike the legacy OSCU proposal, pending/unknown reservations have no expiry.
Expiration, eviction or a restore behind an external mutation can permit duplicates;
real writes stay blocked until retention and recovery/reconciliation are approved.
"""

from __future__ import annotations

import re
import uuid
from urllib.parse import urlsplit

from redis.asyncio import Redis

_RESERVE = """
local key = KEYS[1]
if redis.call('EXISTS', key) == 0 then
  redis.call('HSET', key, 'fingerprint', ARGV[1], 'state', 'pending')
  return 'reserved'
end
local fingerprint = redis.call('HGET', key, 'fingerprint')
local state = redis.call('HGET', key, 'state')
if not fingerprint or not state then return 'unknown' end
if fingerprint ~= ARGV[1] then return 'conflict' end
if state == 'pending' or state == 'completed' or state == 'unknown' then return state end
return 'unknown'
"""
_FINISH = """
if redis.call('HGET', KEYS[1], 'fingerprint') ~= ARGV[1]
  or redis.call('HGET', KEYS[1], 'state') ~= 'pending' then return 0 end
redis.call('HSET', KEYS[1], 'state', ARGV[2])
return 1
"""
_RATE = """
local t = redis.call('TIME')
local now = tonumber(t[1])*1000 + math.floor(tonumber(t[2])/1000)
local window = tonumber(ARGV[1])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now-window)
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[2]) then return 0 end
redis.call('ZADD', KEYS[1], now, ARGV[3])
redis.call('PEXPIRE', KEYS[1], window)
return 1
"""


class RedisFixtureState:
    """Explicit isolated loopback fixture. No automatic connect in the public server."""

    def __init__(self, url: str, namespace: str):
        parsed = urlsplit(url)
        if (
            parsed.scheme != "redis"
            or parsed.hostname != "127.0.0.1"
            or not parsed.port
            or parsed.path != "/0"
            or parsed.query
            or parsed.fragment
            or parsed.username
            or parsed.password
        ):
            raise ValueError("Only isolated loopback Redis fixture URLs are permitted")
        if not re.fullmatch(r"kra-test-[a-f0-9]{32}", namespace):
            raise ValueError("A unique synthetic fixture namespace is required")
        self._prefix = namespace
        self._redis = Redis.from_url(url, decode_responses=True, socket_connect_timeout=2, socket_timeout=2)

    def _key(self, kind: str, value: str) -> str:
        if not re.fullmatch(r"[a-f0-9]{64}", value):
            raise ValueError("Only a digest may be stored")
        return f"{self._prefix}:{kind}:{value}"

    async def reserve(self, key: str, fingerprint: str) -> str:
        self._key("fingerprint", fingerprint)
        return await self._redis.eval(_RESERVE, 1, self._key("journal", key), fingerprint)

    async def finish(self, key: str, fingerprint: str, state: str) -> None:
        if state not in {"completed", "unknown"}:
            raise ValueError("Invalid outcome")
        self._key("fingerprint", fingerprint)
        changed = await self._redis.eval(_FINISH, 1, self._key("journal", key), fingerprint, state)
        if changed != 1:
            raise RuntimeError("Reservation not owned")

    async def allow(self, identity: str, limit: int, window_seconds: int = 60) -> bool:
        if limit < 1 or not 1 <= window_seconds <= 3600:
            raise ValueError("Positive bounded rate policy is required")
        return bool(
            await self._redis.eval(
                _RATE, 1, self._key("rate", identity), window_seconds * 1000, limit, uuid.uuid4().hex
            )
        )

    async def close(self) -> None:
        await self._redis.aclose()
