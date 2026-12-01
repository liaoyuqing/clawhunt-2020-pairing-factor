"""Create the application database if it does not exist yet.

``MATCH_ADMIN_DATABASE_URL`` must point at a maintenance database on the same
server (for example the default maintenance database).  ``MATCH_DATABASE_URL``
names the database to create.  Nothing is dropped: existing databases are left
alone, so the script is safe to re-run.
"""
from __future__ import annotations

import os
import sys

import psycopg
from sqlalchemy.engine import make_url


def main() -> int:
    admin_url = os.environ.get("MATCH_ADMIN_DATABASE_URL", "").strip()
    target_url = os.environ.get("MATCH_DATABASE_URL", "").strip()
    if not admin_url or not target_url:
        print("MATCH_ADMIN_DATABASE_URL and MATCH_DATABASE_URL must be set", file=sys.stderr)
        return 2
    target = make_url(target_url)
    admin = make_url(admin_url)
    with psycopg.connect(
        host=admin.host,
        port=admin.port or 5432,
        user=admin.username,
        password=admin.password,
        dbname=admin.database,
        connect_timeout=15,
    ) as connection:
        connection.autocommit = True
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", (target.database,))
            if cursor.fetchone():
                print(f"database {target.database}: already present")
                return 0
            cursor.execute(f'CREATE DATABASE "{target.database}"')
            print(f"database {target.database}: created")
    return 0


if __name__ == "__main__":
    sys.exit(main())
