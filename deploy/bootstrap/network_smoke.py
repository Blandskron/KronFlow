"""What a disposable Compose project publishes, and who reaches whom inside it. Called by smoke.py."""

import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor

# Service: (PostgreSQL, Redis, Operational, KronIAM, its PostgreSQL, Internet). A service missing here fails the check.
REACH = {
    "gateway": (False, False, True, True, False, True),
    "app": (False, False, True, False, False, False),
    "landing": (False, False, True, False, False, False),
    "auth": (True, True, True, False, False, True),
    "operational": (True, True, True, True, False, True),
    "operational-worker": (True, True, True, False, False, True),
    "agent": (False, True, True, True, False, True),
    "mail": (False, True, True, False, False, True),
    "baileys": (False, False, True, False, False, True),
    "bff": (False, True, True, True, False, True),
    # Operational asks KronIAM in a network of their own, so KronIAM also reaches its port: every route there asks for a credential.
    "kroniam": (False, False, True, True, True, True),
    "kroniam-maintenance": (False, False, False, True, True, False),
    # They share a network with whoever uses them and start no connection.
    "kroniam-postgres": (False, False, False, True, True, False),
    "postgres": (True, False, True, False, False, False),
    "redis": (False, True, True, False, False, False),
}
PORTS = {"postgres": 5432, "redis": 6379, "operational": 8001, "kroniam": 8000, "kroniam-postgres": 5432}
# By address, because a name that does not resolve would prove nothing. The way out is the default route.
PROBE = """
import json, socket, sys
from concurrent.futures import ThreadPoolExecutor
def reached(target):
    with socket.socket() as connection:
        connection.settimeout(3)
        return connection.connect_ex(tuple(target)) == 0
with ThreadPoolExecutor(10) as pool:
    found = [any(pool.map(reached, addresses)) for addresses in json.loads(sys.argv[1])]
print(json.dumps([*found, any(line.split()[1] == "00000000" for line in open("/proc/net/route"))]))
"""


def output(*command):
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", check=True).stdout


def containers(project):
    ids = output("docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={project}").split()
    return {item["Config"]["Labels"]["com.docker.compose.service"]: item for item in json.loads(output("docker", "inspect", *ids))}


def check_ports(running):
    """From outside there is only the gateway."""
    published = {
        (service, port["HostIp"], int(port["HostPort"]))
        for service, item in running.items()
        for ports in item["NetworkSettings"]["Ports"].values()
        for port in ports or ()
    }
    assert published == {
        ("gateway", os.getenv("KRONFLOW_BIND_HOST") or "127.0.0.1", int(os.getenv("GATEWAY_PORT") or 8443)),
    }, published


def check_reach(running):
    targets = json.dumps([
        [(network["IPAddress"], port) for network in running[service]["NetworkSettings"]["Networks"].values()]
        for service, port in PORTS.items()
    ])

    def probe(service):
        # The same probe everywhere: it runs in the network of the container, not with its programs.
        run = ("docker", "run", "--rm", "--network", f"container:{running[service]['Id']}", "python:3.12-slim", "python", "-c", PROBE)
        return tuple(json.loads(output(*run, targets)))

    with ThreadPoolExecutor(4) as pool:
        found = dict(zip(running, pool.map(probe, running)))
    wrong = {service: reach for service, reach in found.items() if REACH.get(service) != reach}
    assert not wrong, f"(PostgreSQL, Redis, Operational, KronIAM, its PostgreSQL, Internet): {wrong}"


def check_networks(project):
    running = containers(project)
    assert len(running) >= len(REACH) - 1, sorted(running)
    check_ports(running)
    check_reach(running)
