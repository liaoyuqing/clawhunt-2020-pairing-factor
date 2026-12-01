"""Stubs for the two upstream sources this factor reads.

1. the dictionary/tag centre (ticket S2-TAX) owns company capability tags;
   some of them are AI suggestions awaiting an operator confirmation;
2. the resource-matching module owns supply items, each carrying exactly one
   capability code.

Both are plain dataclasses here so the factor can be built and tested before
those tickets land.  Swapping them for the real clients is a two-function
change - see README, section 对接点.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from app.match.factor import (
    SOURCE_COMPANY_TAGS,
    SOURCE_SUPPLY_ITEM,
    TAG_SOURCE_MANUAL,
    Candidate,
    CapabilityTag,
)


@dataclass(frozen=True)
class CompanyTagStub:
    """One capability tag on a company profile, as S2-TAX would hand it over."""

    code: str
    source: str = TAG_SOURCE_MANUAL
    confirmed_at: datetime | None = None


@dataclass(frozen=True)
class CompanyStub:
    id: str
    name: str = ""
    tags: tuple[CompanyTagStub, ...] = ()


@dataclass(frozen=True)
class SupplyItemStub:
    """One published resource on the supply side."""

    id: str
    capability: str
    org_id: uuid.UUID | None = None
    site_id: uuid.UUID | None = None
    published_at: datetime | None = None


def tags_from_company(company: CompanyStub) -> tuple[CapabilityTag, ...]:
    """Map profile tags onto factor tags; field path is the profile tag array."""
    return tuple(
        CapabilityTag(
            code=tag.code,
            source_field=SOURCE_COMPANY_TAGS,
            tag_source=tag.source,
            confirmed_at=tag.confirmed_at,
            source_id=company.id,
        )
        for tag in company.tags
    )


def tags_from_supply_item(item: SupplyItemStub) -> tuple[CapabilityTag, ...]:
    """A supply item states its capability itself, so it counts as confirmed."""
    return (
        CapabilityTag(
            code=item.capability,
            source_field=SOURCE_SUPPLY_ITEM,
            tag_source=TAG_SOURCE_MANUAL,
            confirmed_at=item.published_at,
            source_id=item.id,
        ),
    )


def candidate_from_company(
    company: CompanyStub, *, candidate_id: str | None = None
) -> Candidate:
    return Candidate(
        candidate_id=candidate_id or f"company:{company.id}",
        capabilities=tags_from_company(company),
    )


def candidate_from_supply_item(
    item: SupplyItemStub, *, candidate_id: str | None = None
) -> Candidate:
    return Candidate(
        candidate_id=candidate_id or f"supply_item:{item.id}",
        capabilities=tags_from_supply_item(item),
    )
