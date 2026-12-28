import asyncio
import os
import shutil
import socket
import subprocess
import uuid

import pytest
from redis.asyncio import Redis

from app.shared_state import RedisFixtureState


def test_fixture_state_refuses_untrusted_targets():
    prefix = "kra-test-" + uuid.uuid4().hex
    for url in ["redis://example.invalid:6379/0", "redis://127.0.0.1:6379/1", "redis://127.0.0.1/0"]:
        with pytest.raises(ValueError):
            RedisFixtureState(url, prefix)
    with pytest.raises(ValueError):
        RedisFixtureState("redis://127.0.0.1:6379/0", "existing-namespace")


async def test_real_redis_atomic_state_rate_quota_and_restart(tmp_path):
    binary = os.environ.get("KRA_REDIS_FIXTURE_BINARY") or shutil.which("redis-server")
    required = os.environ.get("KRA_REQUIRE_REDIS_FIXTURE") == "1"
    if not binary:
        if required:
            pytest.fail("A real Redis fixture binary is required")
        pytest.skip("No Redis fixture binary; dedicated integration run required")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"redis://127.0.0.1:{port}/0"
    namespace = "kra-test-" + uuid.uuid4().hex
    digest, fingerprint = "a" * 64, "b" * 64
    other = "c" * 64
    process = None

    async def start():
        nonlocal process
        process = subprocess.Popen(
            [
                binary,
                "--bind",
                "127.0.0.1",
                "--port",
                str(port),
                "--dir",
                str(tmp_path),
                "--appendonly",
                "yes",
                "--appendfsync",
                "always",
                "--save",
                "",
                "--maxmemory-policy",
                "noeviction",
                "--protected-mode",
                "yes",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(100):
            if process.poll() is not None:
                pytest.fail("Synthetic Redis failed to start")
            connection = Redis.from_url(url, socket_connect_timeout=0.2, socket_timeout=0.2)
            try:
                if await connection.ping():
                    return
            except Exception:
                pass
            finally:
                await connection.aclose()
            await asyncio.sleep(0.05)
        pytest.fail("Synthetic Redis readiness timeout")

    def stop():
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

    try:
        await start()
        a, b = RedisFixtureState(url, namespace), RedisFixtureState(url, namespace)
        try:
            results = await asyncio.gather(*[state.reserve(digest, fingerprint) for state in [a, b]])
            assert sorted(results) == ["pending", "reserved"]
            assert await b.reserve(digest, other) == "conflict"
            assert await a.reserve(other, fingerprint) == "reserved"
            await a.finish(other, fingerprint, "unknown")
            with pytest.raises(RuntimeError):
                await b.finish(other, fingerprint, "completed")
            decisions = await asyncio.gather(*[(a if i % 2 else b).allow(digest, 3) for i in range(10)])
            assert sum(decisions) == 3
            check = Redis.from_url(url, decode_responses=True)
            try:
                assert await check.ttl(f"{namespace}:journal:{digest}") == -1
                assert await check.hgetall(f"{namespace}:journal:{digest}") == {
                    "state": "pending",
                    "fingerprint": fingerprint,
                }
            finally:
                await check.aclose()
        finally:
            await a.close()
            await b.close()
        stop()
        await start()
        recovered = RedisFixtureState(url, namespace)
        try:
            assert await recovered.reserve(digest, fingerprint) == "pending"
            assert await recovered.reserve(other, fingerprint) == "unknown"
            await recovered.finish(digest, fingerprint, "completed")
            assert await recovered.reserve(digest, fingerprint) == "completed"
            assert await recovered.reserve(digest, other) == "conflict"
        finally:
            await recovered.close()
    finally:
        stop()
