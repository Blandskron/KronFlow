"""Encrypted browser sessions in Redis. Neither the cookie nor a token is readable there."""

import hashlib
import json
import secrets
import time

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

PREFIX = "kronflow:bff:"
LOCK_SECONDS = 30
# A field is only written while the session exists and, for tokens, while the lock is held.
# A sign-out during a renewal therefore never brings the session back.
SAVE = """
if ARGV[1] ~= '' and redis.call('GET', KEYS[2]) ~= ARGV[1] then return 0 end
if redis.call('EXISTS', KEYS[1]) == 0 then return 0 end
redis.call('HSET', KEYS[1], ARGV[2], ARGV[3])
return 1
"""
RELEASE = "if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) end return 0"
# Atomic, so that several processes share one count.
COUNT = """
local used = tonumber(redis.call('GET', KEYS[1]) or '0') + 1
redis.call('SET', KEYS[1], used, 'EX', ARGV[1])
return used
"""


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class Store:
    def __init__(self, redis, keys: list[str], idle_seconds: int, session_seconds: int):
        self.redis, self.idle, self.lifetime = redis, idle_seconds, session_seconds
        self.box = MultiFernet([Fernet(key) for key in keys])

    # Every value carries the name of its slot, so one record cannot be moved to another.
    def seal(self, slot, value):
        return self.box.encrypt(json.dumps([slot, value]).encode()).decode()

    def unseal(self, slot, value):
        try:
            found, content = json.loads(self.box.decrypt(value.encode()))
        except (InvalidToken, ValueError, AttributeError):
            return None
        return content if found == slot else None

    def count(self, name, value, seconds=60):
        """How many times it was seen in this minute, or in this period."""
        key = f"{PREFIX}count:{name}:{fingerprint(value)}:{int(time.time() // seconds)}"
        return int(self.redis.eval(COUNT, 1, key, 2 * seconds))

    def put_login(self, state, value, seconds):
        key = PREFIX + "login:" + fingerprint(state)
        self.redis.set(key, self.seal(key, value), ex=seconds)

    def take_login(self, state):
        """Single use: a replayed callback finds nothing."""
        key = PREFIX + "login:" + fingerprint(state)
        raw = self.redis.getdel(key)
        return self.unseal(key, raw) if raw else None

    def _index(self, subject):
        return PREFIX + "subject:" + fingerprint(subject)

    def create(self, meta, tokens):
        cookie = secrets.token_urlsafe(32)
        key = PREFIX + "session:" + fingerprint(cookie)
        meta = {**meta, "expires": time.time() + self.lifetime, "csrf": secrets.token_urlsafe(32)}
        fields = {"meta": meta, **tokens}
        index = self._index(meta["sub"])
        pipe = self.redis.pipeline(transaction=True)
        pipe.hset(key, mapping={name: self.seal(key + name, value) for name, value in fields.items()})
        pipe.expire(key, min(self.idle, self.lifetime))
        pipe.sadd(index, key)
        pipe.expire(index, self.lifetime)
        pipe.execute()
        return cookie

    def key(self, cookie):
        return PREFIX + "session:" + fingerprint(cookie)

    def load(self, cookie):
        return self.load_key(self.key(cookie))

    def load_key(self, key):
        raw = self.redis.hgetall(key)
        if not raw:
            return None
        tenant = raw.pop("tenant", None)
        session = {name: self.unseal(key + name, value) for name, value in raw.items()}
        if not all(session.get(name) for name in ("meta", "operational", "agent")):
            self.redis.delete(key)
            return None
        return {**session, "key": key, "tenant": int(tenant) if tenant else None}

    def touch(self, session):
        """Slide the idle limit without ever passing the absolute one."""
        left = int(session["meta"]["expires"] - time.time())
        if left <= 0:
            return False
        return bool(self.redis.expire(session["key"], min(self.idle, left)))

    def lock(self, session, api):
        owner = secrets.token_urlsafe(16)
        taken = self.redis.set(f"{session['key']}:lock:{api}", owner, nx=True, ex=LOCK_SECONDS)
        return owner if taken else None

    def unlock(self, session, api, owner):
        self.redis.eval(RELEASE, 1, f"{session['key']}:lock:{api}", owner)

    def save_tokens(self, session, api, owner, tokens):
        key = session["key"]
        return bool(self.redis.eval(SAVE, 2, key, f"{key}:lock:{api}", owner, api, self.seal(key + api, tokens)))

    def save_tenant(self, session, tenant_id):
        # No lock to compare. Redis still checks both keys against the prefix of this service.
        return bool(self.redis.eval(SAVE, 2, session["key"], session["key"], "", "tenant", str(tenant_id)))

    def reload(self, session):
        return self.load_key(session["key"])

    def close(self, session, everywhere=False):
        """Delete one session, or all of the person's, and return what is left to revoke."""
        index = self._index(session["meta"]["sub"])
        keys = {session["key"], *(self.redis.smembers(index) if everywhere else ())}
        closed = [found for found in map(self.load_key, keys) if found]
        self.redis.delete(*keys)
        self.redis.srem(index, *keys)
        return closed
