"""Register KronFlow in KronIAM. Runs inside its image, and repeating it changes nothing.

The manifests and secrets come from initialize.py. Only the public identifiers are written: those of the
clients and that of the default organization, the only one whose people enter KronFlow.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

MANIFESTS = Path("/run/kronflow/clients")
IDENTIFIERS = Path("/clients")


def write(name, identifier):
    path = IDENTIFIERS / name
    if not path.is_file() or path.read_text(encoding="utf-8") != identifier:
        path.write_text(identifier, encoding="utf-8")


def organization():
    """Its command line does not show it."""
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from organizations.models import Organization

    return str(Organization.objects.get(is_default=True).pk)


def main():
    for manifest in sorted(MANIFESTS.glob("*.toml")):
        done = subprocess.run(["kroniam", "register-application", manifest], stdout=subprocess.PIPE, text=True, encoding="utf-8")
        if done.returncode:
            sys.exit(f"KronIAM did not register {manifest.stem}")
        print(f"{manifest.stem}: {done.stdout}", end="")
        found = dict(re.findall(r"Cliente (web|api): client_id (\S+)", done.stdout))
        if set(found) != {"web", "api"}:
            sys.exit(f"KronIAM did not give the identifiers of {manifest.stem}")
        for kind, identifier in found.items():
            write(f"{manifest.stem}-{kind}", identifier)
    write("organization", organization())


if __name__ == "__main__":
    main()
