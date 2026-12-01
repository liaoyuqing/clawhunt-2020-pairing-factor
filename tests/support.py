"""Shared fixtures data: tenants, principals, the ten acceptance cases."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import ROLE_MEMBER, ROLE_OPS_SUPERVISOR, Principal
from app.core.identity import sign_principal
from app.match.factor import Candidate, CapabilityTag, SOURCE_COMPANY_TAGS, SOURCE_SUPPLY_ITEM
from app.match.models import MatchPairing
from app.match.seed import seed_pairings

ORG_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")
SITE_ID = uuid.UUID("22222222-2222-4222-8222-222222222222")
OTHER_SITE_ID = uuid.UUID("33333333-3333-4333-8333-333333333333")
OTHER_ORG_ID = uuid.UUID("44444444-4444-4444-8444-444444444444")

ACTOR = "ops-supervisor-01"
MEMBER = "member-01"

CONFIRMED_AT = datetime(2026, 11, 20, 9, 30, tzinfo=timezone.utc)

#: Signing key used by the tests; the real deployment reads its own from the environment.
IDENTITY_KEY = "test-signing-key-2020-pairing-factor"


def ops_principal(org_id: uuid.UUID = ORG_ID, site_id: uuid.UUID = SITE_ID) -> Principal:
    return Principal.build(
        actor_id=ACTOR,
        org_id=org_id,
        site_id=site_id,
        roles=[ROLE_OPS_SUPERVISOR],
    )


def member_principal(org_id: uuid.UUID = ORG_ID, site_id: uuid.UUID = SITE_ID) -> Principal:
    return Principal.build(
        actor_id=MEMBER,
        org_id=org_id,
        site_id=site_id,
        roles=[ROLE_MEMBER],
    )


def signed_headers(
    actor_id: str = ACTOR,
    role: str = ROLE_OPS_SUPERVISOR,
    *,
    org_id: uuid.UUID = ORG_ID,
    site_id: uuid.UUID = SITE_ID,
    issued_at: int | None = None,
) -> dict[str, str]:
    """Headers a correctly configured gateway would forward."""
    return {
        "X-Principal": sign_principal(actor_id, role, key=IDENTITY_KEY, issued_at=issued_at),
        "X-Org-Id": str(org_id),
        "X-Site-Id": str(site_id),
    }


def seed(session: Session, *, org_id: uuid.UUID = ORG_ID, site_id: uuid.UUID = SITE_ID):
    result = seed_pairings(session, org_id=org_id, site_id=site_id, actor=ACTOR)
    session.commit()
    return result


def rows_of(
    session: Session,
    *,
    org_id: uuid.UUID = ORG_ID,
    site_id: uuid.UUID = SITE_ID,
    algo_version: int | None = None,
) -> list[MatchPairing]:
    statement = select(MatchPairing).where(
        MatchPairing.org_id == org_id,
        MatchPairing.site_id == site_id,
        MatchPairing.deleted_at.is_(None),
    )
    if algo_version is not None:
        statement = statement.where(MatchPairing.algo_version == algo_version)
    statement = statement.order_by(
        MatchPairing.algo_version,
        MatchPairing.demand_type_code,
        MatchPairing.capability_code,
    )
    return list(session.scalars(statement).all())


def strength_map(rows: list[MatchPairing]) -> dict[tuple[str, str], float]:
    return {
        (row.demand_type_code, row.capability_code): float(row.strength)
        for row in rows
    }


@dataclass(frozen=True)
class FactorCase:
    """One row of the ten-pair acceptance table (AC1)."""

    case_id: int
    demand_type_code: str
    capability_code: str
    source: str
    expected: float
    note: str


SUPPLY = SOURCE_SUPPLY_ITEM
COMPANY = SOURCE_COMPANY_TAGS

FACTOR_CASES: tuple[FactorCase, ...] = (
    FactorCase(1, "demand_customer", "cap_channel_resource", SUPPLY, 1.0, "找客户-渠道资源 primary"),
    FactorCase(2, "demand_customer", "cap_brand_communication", SUPPLY, 0.5, "找客户-品牌传播 secondary"),
    FactorCase(3, "demand_customer", "cap_talent", SUPPLY, 0.0, "找客户-人才 unpaired"),
    FactorCase(4, "demand_channel", "cap_channel_resource", COMPANY, 1.0, "找渠道-渠道资源 primary"),
    FactorCase(5, "demand_funding", "cap_funding", SUPPLY, 1.0, "找资金-资金 primary"),
    FactorCase(6, "demand_tech", "cap_product_tech", SUPPLY, 1.0, "找技术-产品技术 primary"),
    FactorCase(7, "demand_talent", "cap_talent", COMPANY, 1.0, "找人才-人才 primary"),
    FactorCase(8, "demand_venue", "cap_venue_space", SUPPLY, 1.0, "找场地-空间场地 primary"),
    FactorCase(9, "demand_policy", "cap_professional_service", SUPPLY, 0.5, "政策申报-专业服务 secondary"),
    FactorCase(10, "demand_overseas", "cap_channel_resource", SUPPLY, 0.5, "出海-渠道资源 secondary"),
)


def candidate_for(case: FactorCase, *, confirmed: bool = True) -> Candidate:
    """Build the fictional candidate of one acceptance case."""
    code = case.capability_code
    if case.source == SUPPLY:
        return Candidate(
            candidate_id=f"supply-{case.case_id:02d}",
            capabilities=(
                CapabilityTag(
                    code=code,
                    source_field=SOURCE_SUPPLY_ITEM,
                    tag_source="manual",
                    confirmed_at=CONFIRMED_AT if confirmed else None,
                    source_id=f"supply-{case.case_id:02d}",
                ),
            ),
        )
    return Candidate(
        candidate_id=f"company-{case.case_id:02d}",
        capabilities=(
            CapabilityTag(
                code=code,
                source_field=SOURCE_COMPANY_TAGS,
                tag_source="manual" if confirmed else "ai",
                confirmed_at=CONFIRMED_AT if confirmed else None,
                source_id=f"company-{case.case_id:02d}",
            ),
        ),
    )
