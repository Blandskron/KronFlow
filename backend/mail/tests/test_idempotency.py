import json

import pytest

from app.email import EmailResult
from app.errors import StoreUnavailable
from app.idempotency import (
    COMPLETED,
    PROCESSING,
    MemoryIdempotencyStore,
    RedisIdempotencyStore,
    build_idempotency_store,
)

RESULT = EmailResult(True, "resend", "re_1", "accepted")


class FakeRedis:
    """Implements the subset of redis.asyncio used by the store, release script included."""

    def __init__(self):
        self.data: dict[str, tuple[str, int | None]] = {}

    async def set(self, key, value, nx=False, ex=None):
        if nx and key in self.data:
            return False
        self.data[key] = (value, ex)
        return True

    async def get(self, key):
        entry = self.data.get(key)
        return entry[0] if entry else None

    async def eval(self, script, numkeys, key, expected):
        if await self.get(key) == expected:
            del self.data[key]
            return 1
        return 0

    async def ping(self):
        return True

    async def aclose(self):
        return None


@pytest.mark.asyncio
async def test_memory_store_lifecycle_and_release():
    store = MemoryIdempotencyStore()
    record, owned = await store.reserve("c", "k", "fp")
    assert owned and record.state == PROCESSING
    existing, owned_again = await store.reserve("c", "k", "fp")
    assert not owned_again and existing == record
    await store.release("c", "k", record)
    assert await store.get("c", "k") is None
    record, _ = await store.reserve("c", "k", "fp")
    await store.complete("c", "k", "fp", RESULT)
    completed = await store.get("c", "k")
    assert completed.state == COMPLETED and completed.result == RESULT
    # Release after completion must not drop the stored result.
    await store.release("c", "k", record)
    assert (await store.get("c", "k")).state == COMPLETED


@pytest.mark.asyncio
async def test_memory_store_expires_locks_and_is_bounded(monkeypatch):
    import app.idempotency as module

    clock = [1000.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: clock[0])
    store = MemoryIdempotencyStore(ttl_seconds=100, lock_seconds=10, max_entries=100)
    await store.reserve("c", "k", "fp")
    clock[0] += 11
    _, owned = await store.reserve("c", "k", "fp")
    assert owned, "an abandoned lock must expire"
    for index in range(150):
        await store.complete("c", f"k{index}", "fp", RESULT)
    assert len(store._records) == 100


@pytest.mark.asyncio
async def test_redis_store_reserve_complete_release_with_ttls():
    fake = FakeRedis()
    store = RedisIdempotencyStore("redis://unused", ttl_seconds=86400, lock_seconds=60, redis_client=fake)
    record, owned = await store.reserve("auth", "key-1", "fp")
    key = "email-gateway:idempotency:auth:key-1"
    assert owned and fake.data[key][1] == 60
    assert json.loads(fake.data[key][0])["state"] == "processing"
    other, owned_again = await store.reserve("auth", "key-1", "fp")
    assert not owned_again and other.token == record.token
    await store.release("auth", "key-1", record)
    assert key not in fake.data
    record, _ = await store.reserve("auth", "key-1", "fp")
    await store.complete("auth", "key-1", "fp", RESULT)
    assert fake.data[key][1] == 86400
    stored = await store.get("auth", "key-1")
    assert stored.result == RESULT and stored.fingerprint == "fp"
    # Compare-and-delete: the stale lock token cannot remove the completed record.
    await store.release("auth", "key-1", record)
    assert key in fake.data
    assert await store.ping() is True


@pytest.mark.asyncio
async def test_redis_store_reads_records_written_before_fingerprints():
    fake = FakeRedis()
    store = RedisIdempotencyStore("redis://unused", redis_client=fake)
    fake.data["email-gateway:idempotency:c:old-done"] = (json.dumps({"success": True, "provider": "resend", "message_id": "re_old", "status": "accepted", "error_code": None}), None)
    fake.data["email-gateway:idempotency:c:old-busy"] = (json.dumps({"status": "processing"}), None)
    done = await store.get("c", "old-done")
    assert done.state == COMPLETED and done.fingerprint is None and done.result.message_id == "re_old"
    busy = await store.get("c", "old-busy")
    assert busy.state == PROCESSING and busy.fingerprint is None


@pytest.mark.asyncio
async def test_redis_store_maps_outages_to_store_unavailable():
    from redis.exceptions import ConnectionError as RedisConnectionError

    class Broken(FakeRedis):
        async def set(self, *args, **kwargs):
            raise RedisConnectionError("down")

        async def ping(self):
            raise RedisConnectionError("down")

    store = RedisIdempotencyStore("redis://unused", redis_client=Broken())
    with pytest.raises(StoreUnavailable):
        await store.reserve("c", "k", "fp")
    assert await store.ping() is False


def test_build_store_selects_backend():
    assert build_idempotency_store("").backend == "memory"
    assert build_idempotency_store("redis://localhost:6379/1").backend == "redis"
