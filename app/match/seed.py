"""Initial seed of the pairing table (``algo_version`` 1).

The eleven rows below are the literal first draft requested by the ticket:
every pair named in the requirement is present, the pairs whose strength was
not written down are recorded as the primary pairing (1.0), and the two
explicitly secondary pairs are 0.5.

Run as ``python -m app.match.seed``; the command is idempotent and prints the
whole version-1 table with strengths so the log is machine readable.
"""
from __future__ import annotations

import os
import sys
import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import build_engine, build_session_factory, session_scope
from app.match.models import MatchPairing

SEED_ALGO_VERSION = 1
PRIMARY = Decimal("1.000")
SECONDARY = Decimal("0.500")


@dataclass(frozen=True)
class SeedPairing:
    demand_type_code: str
    capability_code: str
    strength: Decimal
    label: str

    @property
    def tier(self) -> str:
        return "primary" if self.strength == PRIMARY else "secondary"


SEED_PAIRINGS: tuple[SeedPairing, ...] = (
    SeedPairing("demand_customer", "cap_channel_resource", PRIMARY, "找客户-渠道资源"),
    SeedPairing("demand_customer", "cap_brand_communication", SECONDARY, "找客户-品牌传播"),
    SeedPairing("demand_channel", "cap_channel_resource", PRIMARY, "找渠道-渠道资源"),
    SeedPairing("demand_funding", "cap_funding", PRIMARY, "找资金-资金"),
    SeedPairing("demand_tech", "cap_product_tech", PRIMARY, "找技术-产品技术"),
    SeedPairing("demand_talent", "cap_talent", PRIMARY, "找人才-人才"),
    SeedPairing("demand_venue", "cap_venue_space", PRIMARY, "找场地-空间场地"),
    SeedPairing("demand_policy", "cap_government_relation", PRIMARY, "政策申报-政府关系"),
    SeedPairing("demand_policy", "cap_professional_service", SECONDARY, "政策申报-专业服务"),
    SeedPairing("demand_overseas", "cap_channel_resource", SECONDARY, "出海-渠道资源"),
    SeedPairing("demand_overseas", "cap_professional_service", SECONDARY, "出海-专业服务"),
)

EXPECTED_SEED_COUNT = len(SEED_PAIRINGS)


@dataclass(frozen=True)
class SeedResult:
    algo_version: int
    inserted: int
    existing: int

    @property
    def total(self) -> int:
        return self.inserted + self.existing


def seed_pairings(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    actor: str,
    algo_version: int = SEED_ALGO_VERSION,
) -> SeedResult:
    """Insert the first draft once; a second call is a no-op by design."""
    if algo_version < 1:
        raise ValueError("algo_version must be >= 1")
    newest = session.scalar(
        select(func.max(MatchPairing.algo_version)).where(
            MatchPairing.org_id == org_id,
            MatchPairing.site_id == site_id,
            MatchPairing.deleted_at.is_(None),
        )
    )
    if newest is not None and newest > algo_version:
        raise ValueError(
            f"cannot seed version {algo_version}: version {newest} already published"
        )
    present = session.scalar(
        select(func.count())
        .select_from(MatchPairing)
        .where(
            MatchPairing.org_id == org_id,
            MatchPairing.site_id == site_id,
            MatchPairing.algo_version == algo_version,
            MatchPairing.deleted_at.is_(None),
        )
    )
    if present:
        return SeedResult(algo_version=algo_version, inserted=0, existing=int(present))
    for pairing in SEED_PAIRINGS:
        session.add(
            MatchPairing(
                org_id=org_id,
                site_id=site_id,
                demand_type_code=pairing.demand_type_code,
                capability_code=pairing.capability_code,
                strength=pairing.strength,
                algo_version=algo_version,
                created_by=actor,
            )
        )
    session.flush()
    return SeedResult(algo_version=algo_version, inserted=len(SEED_PAIRINGS), existing=0)


def main(argv: list[str] | None = None) -> int:
    del argv
    org_id = uuid.UUID(os.environ["MATCH_SEED_ORG_ID"])
    site_id = uuid.UUID(os.environ["MATCH_SEED_SITE_ID"])
    actor = os.environ.get("MATCH_SEED_ACTOR", "ops-supervisor-01")
    engine = build_engine()
    factory = build_session_factory(engine)
    try:
        with session_scope(factory) as session:
            result = seed_pairings(session, org_id=org_id, site_id=site_id, actor=actor)
            rows = session.scalars(
                select(MatchPairing)
                .where(
                    MatchPairing.org_id == org_id,
                    MatchPairing.site_id == site_id,
                    MatchPairing.deleted_at.is_(None),
                )
                .order_by(MatchPairing.demand_type_code, MatchPairing.capability_code)
            ).all()
    finally:
        engine.dispose()
    print(f"seed: algo_version={result.algo_version} inserted={result.inserted} existing={result.existing}")
    print("algo_version\tdemand_type_code\tcapability_code\tstrength\ttier\tcreated_by")
    labels = {(p.demand_type_code, p.capability_code): p for p in SEED_PAIRINGS}
    for row in rows:
        meta = labels[(row.demand_type_code, row.capability_code)]
        print(
            f"{row.algo_version}\t{row.demand_type_code}\t{row.capability_code}\t"
            f"{row.strength}\t{meta.tier}\t{row.created_by}"
        )
    print(f"rows_total={len(rows)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
