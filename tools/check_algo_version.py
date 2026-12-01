"""Acceptance evidence for AC4: publish a revision, prove the version moves.

Reads version 1, snapshots its rows, publishes one added pair (which must
produce version 2), re-reads version 1 to prove it is untouched, then retires
version 2 so the database is left exactly as it was found.
"""
from __future__ import annotations

import os
import sys
import uuid
from decimal import Decimal

from sqlalchemy import func, select

from app.core.auth import Principal, ROLE_OPS_SUPERVISOR
from app.core.db import build_engine, build_session_factory, session_scope
from app.match.models import MatchPairing
from app.match.pairings import (
    PairingChange,
    current_algo_version,
    list_versions,
    load_pairings,
    publish_revision,
    retire_algo_version,
)
from app.match.seed import seed_pairings

ORG_ID = uuid.UUID(os.environ.get("MATCH_ORG_ID", "11111111-1111-4111-8111-111111111111"))
SITE_ID = uuid.UUID(os.environ.get("MATCH_SITE_ID", "22222222-2222-4222-8222-222222222222"))
ACTOR = os.environ.get("MATCH_SEED_ACTOR", "ops-supervisor-01")


def _ops() -> Principal:
    return Principal.build(
        actor_id=ACTOR, org_id=ORG_ID, site_id=SITE_ID, roles=[ROLE_OPS_SUPERVISOR]
    )


def _row_count(session, algo_version: int, *, include_deleted: bool = False) -> int:
    statement = select(func.count()).select_from(MatchPairing).where(
        MatchPairing.org_id == ORG_ID,
        MatchPairing.site_id == SITE_ID,
        MatchPairing.algo_version == algo_version,
    )
    if not include_deleted:
        statement = statement.where(MatchPairing.deleted_at.is_(None))
    return int(session.scalar(statement) or 0)


def main() -> int:
    engine = build_engine()
    factory = build_session_factory(engine)
    ok = True
    try:
        with session_scope(factory) as session:
            seed_pairings(session, org_id=ORG_ID, site_id=SITE_ID, actor=ACTOR)
            session.flush()
            before_version = current_algo_version(session, org_id=ORG_ID, site_id=SITE_ID)
            before_rows = load_pairings(
                session, org_id=ORG_ID, site_id=SITE_ID, algo_version=before_version
            )
            before_ids = sorted(str(row.id) for row in before_rows)
            before_pairs = sorted(
                (row.demand_type_code, row.capability_code, str(row.strength))
                for row in before_rows
            )
            print(
                f"tenant org_id={ORG_ID} site_id={SITE_ID}"
            )
            print(f"version_before={before_version} rows_before={len(before_rows)}")
            result = publish_revision(
                session,
                principal=_ops(),
                changes=[PairingChange("demand_customer", "cap_talent", Decimal("0.500"))],
            )
            session.flush()
            after_version = current_algo_version(session, org_id=ORG_ID, site_id=SITE_ID)
            print(
                f"publish previous={result.previous_algo_version} current={result.algo_version} "
                f"added={result.added} updated={result.updated} retired={result.retired} "
                f"total={result.total}"
            )
            print(f"version_after={after_version} increment={after_version - before_version}")
            after_rows = load_pairings(
                session, org_id=ORG_ID, site_id=SITE_ID, algo_version=before_version
            )
            after_ids = sorted(str(row.id) for row in after_rows)
            after_pairs = sorted(
                (row.demand_type_code, row.capability_code, str(row.strength))
                for row in after_rows
            )
            print(
                f"old_version_rows after={len(after_rows)} before={len(before_rows)} "
                f"ids_unchanged={after_ids == before_ids} pairs_unchanged={after_pairs == before_pairs}"
            )
            print(
                f"new_version_rows={_row_count(session, after_version)} "
                f"versions={list_versions(session, org_id=ORG_ID, site_id=SITE_ID)}"
            )
            ok = ok \
                and after_version == before_version + 1 \
                and after_ids == before_ids \
                and after_pairs == before_pairs \
                and _row_count(session, after_version) == len(before_rows) + 1
            retired = retire_algo_version(
                session, principal=_ops(), algo_version=after_version
            )
            session.flush()
            print(
                f"retire version={retired.retired_version} rows_soft_deleted="
                f"{retired.rows_soft_deleted} current={retired.current_algo_version}"
            )
            print(
                f"final rows_version_{before_version}={_row_count(session, before_version)} "
                f"rows_version_{after_version}_live={_row_count(session, after_version)} "
                f"rows_version_{after_version}_all={_row_count(session, after_version, include_deleted=True)}"
            )
            print(f"ac4_result={'PASS' if ok else 'FAIL'}")
    finally:
        engine.dispose()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
