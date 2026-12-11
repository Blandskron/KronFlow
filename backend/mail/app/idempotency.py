"""Per-client idempotency for sends.

A key moves ``processing`` (short lock) -> ``completed`` (result kept for the TTL).
The lock is released when the send fails, so the caller can retry with the same key;
Resend also receives that key and deduplicates on its side for 24 h.

Each record carries a fingerprint of the request so a reused key with different
content is rejected instead of silently returning another message's result.
"""

import asyncio
import json
import time
import uuid
from collections import OrderedDict
from dataclasses import asdict, dataclass
from typing import Protocol

from .email import EmailResult
from .errors import StoreUnavailable

# Kept from the pre-rename "email-gateway" so in-flight records survive the upgrade.
REDIS_KEY_PREFIX = "email-gateway:idempotency:"

PROCESSING = "processing"
COMPLETED = "completed"


@dataclass(frozen=True)
class IdempotencyRecord:
    state: str
    # None only for records written before fingerprints existed.
    fingerprint: str | None
    result: EmailResult | None = None
    token: str | None = None


class IdempotencyStore(Protocol):
    backend: str

    async def reserve(self, client_id: str, key: str, fingerprint: str) -> tuple[IdempotencyRecord, bool]:
        """Return ``(record, True)`` when this caller now owns the key, else the existing record."""
        ...

    async def get(self, client_id: str, key: str) -> IdempotencyRecord | None:
        ...

    async def complete(self, client_id: str, key: str, fingerprint: str, result: EmailResult) -> None:
        ...

    async def release(self, client_id: str, key: str, record: IdempotencyRecord) -> None:
        ...

    async def ping(self) -> bool:
        ...


class MemoryIdempotencyStore:
    """Single-process store for development and tests; bounded and expiring."""

    backend = "memory"

    def __init__(self, ttl_seconds: int = 86_400, lock_seconds: int = 60, max_entries: int = 10_000):
        self.ttl_seconds = ttl_seconds
        self.lock_seconds = lock_seconds
        self.max_entries = max(100, max_entries)
        self._records: OrderedDict[tuple[str, str], tuple[float, IdempotencyRecord]] = OrderedDict()
        self._lock = asyncio.Lock()

    def _live(self, pair: tuple[str, str]) -> IdempotencyRecord | None:
        entry = self._records.get(pair)
        if entry is None:
            return None
        expires_at, record = entry
        if expires_at <= time.monotonic():
            del self._records[pair]
            return None
        return record

    def _put(self, pair: tuple[str, str], record: IdempotencyRecord, ttl: int) -> None:
        self._records[pair] = (time.monotonic() + ttl, record)
        self._records.move_to_end(pair)
        while len(self._records) > self.max_entries:
            self._records.popitem(last=False)

    async def reserve(self, client_id: str, key: str, fingerprint: str) -> tuple[IdempotencyRecord, bool]:
        async with self._lock:
            pair = (client_id, key)
            existing = self._live(pair)
            if existing is not None:
                return existing, False
            record = IdempotencyRecord(PROCESSING, fingerprint, token=uuid.uuid4().hex)
            self._put(pair, record, self.lock_seconds)
            return record, True

    async def get(self, client_id: str, key: str) -> IdempotencyRecord | None:
        async with self._lock:
            return self._live((client_id, key))

    async def complete(self, client_id: str, key: str, fingerprint: str, result: EmailResult) -> None:
        async with self._lock:
            self._put((client_id, key), IdempotencyRecord(COMPLETED, fingerprint, result), self.ttl_seconds)

    async def release(self, client_id: str, key: str, record: IdempotencyRecord) -> None:
        async with self._lock:
            pair = (client_id, key)
            if self._live(pair) == record:
                del self._records[pair]

    async def ping(self) -> bool:
        return True


_RELEASE_SCRIPT = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('DEL', KEYS[1])
end
return 0
"""


def _encode(record: IdempotencyRecord) -> str:
    data: dict = {"state": record.state, "fingerprint": record.fingerprint}
    if record.token:
        data["token"] = record.token
    if record.result is not None:
        data["result"] = asdict(record.result)
    return json.dumps(data, separators=(",", ":"), sort_keys=True)


def _decode(raw: str) -> IdempotencyRecord:
    data = json.loads(raw)
    if "state" not in data:
        # Pre-fingerprint format: {"status": "processing"} or a flat EmailResult.
        if data.get("status") == PROCESSING:
            return IdempotencyRecord(PROCESSING, None)
        return IdempotencyRecord(COMPLETED, None, EmailResult(**data))
    result = EmailResult(**data["result"]) if data.get("result") else None
    return IdempotencyRecord(data["state"], data.get("fingerprint"), result, data.get("token"))


class RedisIdempotencyStore:
    backend = "redis"

    def __init__(self, redis_url: str, ttl_seconds: int = 86_400, lock_seconds: int = 60, redis_client=None):
        if redis_client is not None:
            self.redis = redis_client
        else:
            from redis.asyncio import Redis

            self.redis = Redis.from_url(
                redis_url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2
            )
        self.ttl_seconds = ttl_seconds
        self.lock_seconds = lock_seconds

    @staticmethod
    def _key(client_id: str, key: str) -> str:
        return f"{REDIS_KEY_PREFIX}{client_id}:{key}"

    async def _call(self, coro):
        from redis.exceptions import RedisError

        try:
            return await coro
        except (RedisError, OSError) as exc:
            raise StoreUnavailable() from exc

    async def reserve(self, client_id: str, key: str, fingerprint: str) -> tuple[IdempotencyRecord, bool]:
        record = IdempotencyRecord(PROCESSING, fingerprint, token=uuid.uuid4().hex)
        redis_key = self._key(client_id, key)
        if await self._call(self.redis.set(redis_key, _encode(record), nx=True, ex=self.lock_seconds)):
            return record, True
        existing = await self.get(client_id, key)
        if existing is None:
            # Expired between SET NX and GET: report as in progress, the caller retries.
            return IdempotencyRecord(PROCESSING, fingerprint), False
        return existing, False

    async def get(self, client_id: str, key: str) -> IdempotencyRecord | None:
        raw = await self._call(self.redis.get(self._key(client_id, key)))
        return _decode(raw) if raw else None

    async def complete(self, client_id: str, key: str, fingerprint: str, result: EmailResult) -> None:
        record = IdempotencyRecord(COMPLETED, fingerprint, result)
        await self._call(self.redis.set(self._key(client_id, key), _encode(record), ex=self.ttl_seconds))

    async def release(self, client_id: str, key: str, record: IdempotencyRecord) -> None:
        # Compare-and-delete: never drop a lock another request took after ours expired.
        await self._call(self.redis.eval(_RELEASE_SCRIPT, 1, self._key(client_id, key), _encode(record)))

    async def ping(self) -> bool:
        try:
            return bool(await self._call(self.redis.ping()))
        except StoreUnavailable:
            return False

    async def close(self) -> None:
        await self.redis.aclose()


def build_idempotency_store(redis_url: str, *, ttl_seconds: int = 86_400, lock_seconds: int = 60) -> IdempotencyStore:
    if redis_url:
        return RedisIdempotencyStore(redis_url, ttl_seconds=ttl_seconds, lock_seconds=lock_seconds)
    return MemoryIdempotencyStore(ttl_seconds=ttl_seconds, lock_seconds=lock_seconds)
