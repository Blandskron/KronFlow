"""Offline rehearsal. No application settings, Auth connection or automatic execution."""

import argparse
import json
import os
from pathlib import Path

from app.services.admin_snapshot import SnapshotError, import_snapshot
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", type=Path)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Use a dedicated Operational staging database",
    )
    args = parser.parse_args()
    engine = None
    try:
        if args.apply:
            url = make_url(os.environ["ADMIN_STAGING_DATABASE_URL"])
            if (
                url.drivername != "postgresql+psycopg"
                or not url.database
                or not url.database.startswith("kf_admin_stage_")
            ):
                parser.error("expected dedicated kf_admin_stage_* PostgreSQL database")
            engine = create_engine(url, hide_parameters=True)
            with engine.connect() as conn:
                if (
                    conn.exec_driver_sql("SELECT current_database()").scalar_one()
                    != url.database
                ):
                    parser.error("staging database mismatch")
        else:
            engine = create_engine("sqlite://", hide_parameters=True)
        print(
            json.dumps(
                import_snapshot(engine, args.snapshot.read_bytes()), sort_keys=True
            )
        )
    except SnapshotError as exc:
        parser.error(str(exc))
    except (SQLAlchemyError, OSError, KeyError, ValueError):
        parser.error("snapshot or staging database unavailable")
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    main()
