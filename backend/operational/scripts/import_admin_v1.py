"""Offline by default. No application settings, Auth connection or automatic execution."""

import argparse
import json
from pathlib import Path

from app.services.admin_migrations import migrate, product_engine
from app.services.admin_snapshot import SnapshotError, bind, import_snapshot
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", type=Path)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Migrate and load the store named by PRODUCT_ADMIN_DATABASE_URL",
    )
    args = parser.parse_args()
    engine = None
    try:
        if args.apply:
            engine = product_engine()
        else:
            engine = bind(create_engine("sqlite://", hide_parameters=True))
        migrate(engine)
        print(
            json.dumps(
                import_snapshot(engine, args.snapshot.read_bytes()), sort_keys=True
            )
        )
    except SnapshotError as exc:
        parser.error(str(exc))
    except (SQLAlchemyError, OSError, KeyError, ValueError):
        parser.error("snapshot or store unavailable")
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    main()
