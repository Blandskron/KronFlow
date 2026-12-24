"""Server side of the task 23 lab: real services, plus the operator actions the browser asks for."""

import importlib.util
import json
import sys
import time

from apis_smoke import PORTS, ROOT, main, prepare, start, wait
from cryptography.fernet import Fernet

BFF = ROOT / "backend/bff"


def exercise(config, work, cleanup):
    lab = prepare(config, work, cleanup, both_tenants=True)
    key = Fernet.generate_key().decode()
    log = cleanup.enter_context(open(work / "bff.log", "w+"))
    environment = dict(
        BFF_PUBLIC_ORIGIN="https://127.0.0.1:8802", BFF_ISSUER=config["issuer"], BFF_ORGANIZATION=config["organization"],
        BFF_SESSION_KEYS=key, BFF_REDIS_URL="redis://127.0.0.1:16379/1", BFF_TRUSTED_PROXY_COUNT="1",
        BFF_CONTEXT_URL=f"http://127.0.0.1:{PORTS['operational']}", BFF_CONTEXT_TOKEN=lab.bff_token,
    )
    for name, port in PORTS.items():
        client = config["clients"][name]["web"]
        environment.update({
            f"BFF_{name.upper()}_URL": f"http://127.0.0.1:{port}",
            f"BFF_{name.upper()}_RESOURCE": config["resources"][name],
            f"BFF_{name.upper()}_CLIENT_ID": client["id"], f"BFF_{name.upper()}_CLIENT_SECRET": client["secret"],
        })
    # Two processes: the renewal lock must work between them, not only between threads.
    start(cleanup, "app.main:create_app", 18094, BFF, environment, "--factory", "--workers", "2", log=log)
    wait("http://127.0.0.1:18094/bff/health")

    from redis import Redis

    # By its path: "app" is already Operational in this process.
    spec = importlib.util.spec_from_file_location("bff_store", BFF / "app/store.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    PREFIX, Store = module.PREFIX, module.Store

    redis = Redis.from_url(environment["BFF_REDIS_URL"], decode_responses=True)
    cleanup.callback(redis.close)
    store = Store(redis, [key], 3600, 28800)
    actor, generation, seen = lab.owner.pk, 0, set()

    def sessions():
        keys = [k for k in redis.scan_iter(PREFIX + "session:*") if ":lock:" not in k]
        return [found for found in map(store._load, keys) if found]

    def move(state, *link):
        nonlocal generation
        generation = lab.identity.transition(lab.engine, actor, state, generation, *link)
        time.sleep(1.1)  # The issue time derived from KronIAM has whole seconds.

    def tokens():
        found = {s[api][kind] for s in sessions() for api in PORTS for kind in ("access", "refresh")}
        seen.update(found)
        return sorted(found)

    def act(action):
        if action == "LINK":
            move("linking", config["issuer"], config["subject"])
            move("external")
        elif action == "CUT":
            move("blocked")
            move("external")
        elif action == "EXPIRE":
            for session in sessions():
                for api in PORTS:
                    redis.hset(session["key"], api, store.seal(session["key"] + api, {**session[api], "exp": 0}))
        elif action == "IDLE":
            for session in sessions():
                redis.delete(session["key"])
        elif action == "COUNT":
            return len(sessions())
        elif action == "TOKENS":
            return tokens()
        elif action == "LEAKS":
            tokens()
            assert seen
            dump = [log.seek(0), log.read()][1]
            for name in redis.scan_iter("*"):
                dump += name + repr({"hash": redis.hgetall, "set": redis.smembers, "string": redis.get}[redis.type(name)](name))
            assert not [value for value in (*seen, *config["emails"], config["subject"], "code=") if value in dump]
        else:
            raise AssertionError("unknown action")
        return None

    # The prefix separates the answers from the log lines of the services.
    print('>"READY"', flush=True)
    for line in sys.stdin:
        print(">" + json.dumps(act(line.strip())), flush=True)


if __name__ == "__main__":
    main(exercise)
