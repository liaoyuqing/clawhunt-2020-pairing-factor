"""Complementary-fit factor: demand type x candidate capability.

The factor answers one question: *how well does this candidate fit this demand
type?*  Answer = the greatest pairing strength among the candidate capabilities
that the current algorithm version pairs with the demand type, normalised to
0-1 (primary pair 1.0, secondary pair 0.5, no pair 0.0).  Every hit is returned
with evidence: the matched pair, the field path the capability came from, and
the moment that tag was confirmed.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.match.pairings import CODE_PATTERN, current_algo_version, pairing_strengths

SOURCE_COMPANY_TAGS = "company.tags.capability"
SOURCE_SUPPLY_ITEM = "supply_item.capability"

TAG_SOURCE_MANUAL = "manual"
TAG_SOURCE_AI = "ai"


@dataclass(frozen=True)
class CapabilityTag:
    """One capability assertion plus where it came from and when it was confirmed."""

    code: str
    source_field: str
    tag_source: str = TAG_SOURCE_MANUAL
    confirmed_at: datetime | None = None
    source_id: str | None = None

    @property
    def eligible(self) -> bool:
        """An AI suggestion that nobody confirmed is not evidence of anything."""
        return not (self.tag_source == TAG_SOURCE_AI and self.confirmed_at is None)


@dataclass(frozen=True)
class Candidate:
    """A company or a supply item, reduced to what the factor needs."""

    candidate_id: str
    capabilities: tuple[CapabilityTag, ...] = ()


@dataclass(frozen=True)
class FactorHit:
    """One matched (demand, capability) pair together with its provenance."""

    demand_type_code: str
    capability_code: str
    strength: Decimal
    source_field: str
    tag_source: str
    confirmed_at: datetime | None
    source_id: str | None

    def as_dict(self) -> dict[str, object]:
        return {
            "demand_type_code": self.demand_type_code,
            "capability_code": self.capability_code,
            "strength": float(self.strength),
            "source_field": self.source_field,
            "tag_source": self.tag_source,
            "confirmed_at": self.confirmed_at.isoformat() if self.confirmed_at else None,
            "source_id": self.source_id,
        }


@dataclass(frozen=True)
class FactorScore:
    """The 0-1 score plus everything needed to explain it."""

    demand_type_code: str
    candidate_id: str
    algo_version: int
    score: float
    matched: tuple[FactorHit, ...] = ()
    skipped: tuple[CapabilityTag, ...] = ()

    @property
    def top(self) -> FactorHit | None:
        return self.matched[0] if self.matched else None

    def to_evidence(self) -> dict[str, object]:
        top = self.top
        return {
            "demand_type_code": self.demand_type_code,
            "capability_code": top.capability_code if top else None,
            "strength": float(top.strength) if top else 0.0,
            "score": self.score,
            "source_field": top.source_field if top else None,
            "confirmed_at": top.confirmed_at.isoformat() if top and top.confirmed_at else None,
            "algo_version": self.algo_version,
            "candidate_id": self.candidate_id,
            "source_id": top.source_id if top else None,
            "skipped_unconfirmed_tags": len(self.skipped),
            "matches": [hit.as_dict() for hit in self.matched],
        }


def _check_demand(demand_type_code: str) -> str:
    if not isinstance(demand_type_code, str) or not demand_type_code.strip():
        raise ValueError("demand_type_code must be a non-empty string")
    demand = demand_type_code.strip()
    if not CODE_PATTERN.match(demand):
        raise ValueError(f"demand_type_code must match {CODE_PATTERN.pattern}: got {demand!r}")
    return demand


def score_candidate(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    demand_type_code: str,
    candidate: Candidate,
    algo_version: int | None = None,
) -> FactorScore:
    """Score one candidate against one demand type at one algorithm version."""
    demand = _check_demand(demand_type_code)
    version = (
        algo_version
        if algo_version is not None
        else current_algo_version(session, org_id=org_id, site_id=site_id)
    )
    skipped = tuple(tag for tag in candidate.capabilities if not tag.eligible)
    if version <= 0:
        return FactorScore(
            demand_type_code=demand,
            candidate_id=candidate.candidate_id,
            algo_version=0,
            score=0.0,
            skipped=skipped,
        )
    strengths = pairing_strengths(
        session, org_id=org_id, site_id=site_id, algo_version=version
    )
    matched: list[FactorHit] = []
    for tag in candidate.capabilities:
        if not tag.eligible:
            continue
        strength = strengths.get((demand, tag.code))
        if strength is None:
            continue
        matched.append(
            FactorHit(
                demand_type_code=demand,
                capability_code=tag.code,
                strength=Decimal(strength),
                source_field=tag.source_field,
                tag_source=tag.tag_source,
                confirmed_at=tag.confirmed_at,
                source_id=tag.source_id,
            )
        )
    matched.sort(key=lambda hit: (-hit.strength, hit.capability_code))
    score = float(matched[0].strength) if matched else 0.0
    score = min(max(score, 0.0), 1.0)
    return FactorScore(
        demand_type_code=demand,
        candidate_id=candidate.candidate_id,
        algo_version=version,
        score=score,
        matched=tuple(matched),
        skipped=skipped,
    )


def score_candidates(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    demand_type_code: str,
    candidates: list[Candidate],
    algo_version: int | None = None,
) -> list[FactorScore]:
    """Batch helper; one pairing read, same rules, stable order (score desc)."""
    scores = [
        score_candidate(
            session,
            org_id=org_id,
            site_id=site_id,
            demand_type_code=demand_type_code,
            candidate=candidate,
            algo_version=algo_version,
        )
        for candidate in candidates
    ]
    scores.sort(key=lambda score: (-score.score, score.candidate_id))
    return scores


def assert_pairing_table_ready(session: Session, *, org_id: uuid.UUID, site_id: uuid.UUID) -> int:
    """Guard used by the API: refuse to score on a tenant with no table rows."""
    version = current_algo_version(session, org_id=org_id, site_id=site_id)
    if version == 0:
        raise RuntimeError(
            "match_pairing has no live version for this tenant; seed version 1 first"
        )
    return version


__all__ = [
    "Candidate",
    "CapabilityTag",
    "FactorHit",
    "FactorScore",
    "SOURCE_COMPANY_TAGS",
    "SOURCE_SUPPLY_ITEM",
    "TAG_SOURCE_AI",
    "TAG_SOURCE_MANUAL",
    "score_candidate",
    "score_candidates",
]
