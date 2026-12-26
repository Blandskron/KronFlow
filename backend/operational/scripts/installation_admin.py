"""Who administers this installation of KronFlow: plans, suspensions and messages of the public site.

    python -m scripts.installation_admin list
    python -m scripts.installation_admin designate person@example.com
    python -m scripts.installation_admin revoke person@example.com

The person must have entered at least once and belong to a company. Every change is recorded.
"""

import argparse
import sys

from app.core.database import engine
from app.services.admin_migrations import migrate
from app.services.platform_admin import administrators, designate


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("list", "designate", "revoke"))
    parser.add_argument("email", nargs="?", default="")
    args = parser.parse_args(argv)
    if (args.action == "list") == bool(args.email):
        parser.error("designate and revoke need an email, and list does not")
    migrate(engine)
    if args.action == "list":
        for row in administrators(engine):
            state = "verified" if row["email_verified"] else "not verified"
            print(f"{row['email'] or 'without a company'} ({state}) {row['issuer']} {row['subject']}")
        return 0
    try:
        changed = designate(engine, args.email, revoke=args.action == "revoke")
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    print("Done" if changed else "Nothing to change")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
