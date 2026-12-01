"""HTTP surface: read the table, publish a revision, score a candidate."""
from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.auth import (
    PERM_MATCH_PAIRING_CONFIG,
    PERM_MATCH_PAIRING_READ,
    PermissionDenied,
    Principal,
    require_permission,
)
from app.core.db import build_engine, build_session_factory
from app.match import pairings as pairing_service
from app.match.factor import Candidate, CapabilityTag, FactorScore, score_candidate

router = APIRouter(prefix="/api/match", tags=["match"])


def get_session() -> Iterator[Session]:
    """One session per request; the engine is built from the environment."""
    engine = build_engine()
    factory = build_session_factory(engine)
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
        engine.dispose()


def _uuid_param(name: str, value: str | None) -> uuid.UUID:
    if not value:
        raise HTTPException(
            status_code=401,
            detail={"code": "not_authenticated", "message": f"missing header {name}"},
        )
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=401,
            detail={"code": "not_authenticated", "message": f"malformed header {name}"},
        ) from exc


def _split_header(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in value.split(",") if part.strip()]


def get_principal(
    x_actor_id: str | None = Header(default=None),
    x_org_id: str | None = Header(default=None),
    x_site_id: str | None = Header(default=None),
    x_actor_roles: str | None = Header(default=None),
    x_actor_permissions: str | None = Header(default=None),
) -> Principal:
    """Resolve the caller.  In production the gateway fills these headers."""
    if not x_actor_id:
        raise HTTPException(
            status_code=401,
            detail={"code": "not_authenticated", "message": "missing header x-actor-id"},
        )
    return Principal.build(
        actor_id=x_actor_id,
        org_id=_uuid_param("x-org-id", x_org_id),
        site_id=_uuid_param("x-site-id", x_site_id),
        roles=_split_header(x_actor_roles),
        permissions=_split_header(x_actor_permissions),
    )


class PairingOut(BaseModel):
    demand_type_code: str
    capability_code: str
    strength: float
    algo_version: int
    created_by: str


class PairingListOut(BaseModel):
    org_id: str
    site_id: str
    algo_version: int
    is_current: bool
    available_versions: list[int]
    count: int
    items: list[PairingOut]


@router.get("/pairings", response_model=PairingListOut)
def list_pairings(
    algo_version: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
    principal: Principal = Depends(get_principal),
) -> PairingListOut:
    """Full pairing set of one version; defaults to the current version."""
    require_permission(principal, PERM_MATCH_PAIRING_READ)
    org_id, site_id = principal.org_id, principal.site_id
    current = pairing_service.current_algo_version(
        session, org_id=org_id, site_id=site_id
    )
    versions = pairing_service.list_versions(session, org_id=org_id, site_id=site_id)
    if algo_version is not None and algo_version not in versions:
        raise HTTPException(
            status_code=404,
            detail={"code": "version_not_found", "message": f"algo_version {algo_version}"},
        )
    version = algo_version if algo_version is not None else current
    rows = pairing_service.load_pairings(
        session, org_id=org_id, site_id=site_id, algo_version=version
    )
    return PairingListOut(
        org_id=str(org_id),
        site_id=str(site_id),
        algo_version=version,
        is_current=version == current,
        available_versions=versions,
        count=len(rows),
        items=[
            PairingOut(
                demand_type_code=row.demand_type_code,
                capability_code=row.capability_code,
                strength=float(row.strength),
                algo_version=row.algo_version,
                created_by=row.created_by,
            )
            for row in rows
        ],
    )


class PairingChangeIn(BaseModel):
    demand_type_code: str
    capability_code: str
    strength: float | None = None


class PublishIn(BaseModel):
    changes: list[PairingChangeIn] = Field(min_length=1)
    note: str | None = None


@router.post("/pairings", status_code=201)
def publish_pairings(
    payload: PublishIn,
    session: Session = Depends(get_session),
    principal: Principal = Depends(get_principal),
) -> dict[str, object]:
    """Publish a revision: copies the live version into version + 1."""
    require_permission(principal, PERM_MATCH_PAIRING_CONFIG)
    changes = [
        pairing_service.PairingChange(
            demand_type_code=item.demand_type_code,
            capability_code=item.capability_code,
            strength=None if item.strength is None else Decimal(str(item.strength)),
        )
        for item in payload.changes
    ]
    try:
        result = pairing_service.publish_revision(
            session, principal=principal, changes=changes
        )
    except (pairing_service.InvalidCodeError, pairing_service.InvalidStrengthError) as exc:
        raise HTTPException(
            status_code=422, detail={"code": "invalid_change", "message": str(exc)}
        ) from exc
    except pairing_service.UnknownPairingError as exc:
        raise HTTPException(
            status_code=404, detail={"code": "unknown_pairing", "message": str(exc)}
        ) from exc
    except pairing_service.PairingError as exc:
        raise HTTPException(
            status_code=409, detail={"code": "revision_refused", "message": str(exc)}
        ) from exc
    return {
        "previous_algo_version": result.previous_algo_version,
        "algo_version": result.algo_version,
        "added": result.added,
        "updated": result.updated,
        "retired": result.retired,
        "total": result.total,
    }


@router.delete("/pairings/versions/{algo_version}")
def retire_version(
    algo_version: int,
    session: Session = Depends(get_session),
    principal: Principal = Depends(get_principal),
) -> dict[str, object]:
    """Emergency rollback: soft-delete the current version, previous one revives."""
    require_permission(principal, PERM_MATCH_PAIRING_CONFIG)
    try:
        result = pairing_service.retire_algo_version(
            session, principal=principal, algo_version=algo_version
        )
    except pairing_service.UnknownPairingError as exc:
        raise HTTPException(
            status_code=404, detail={"code": "unknown_version", "message": str(exc)}
        ) from exc
    return {
        "retired_version": result.retired_version,
        "rows_soft_deleted": result.rows_soft_deleted,
        "current_algo_version": result.current_algo_version,
    }


class CapabilityTagIn(BaseModel):
    code: str
    source_field: str
    tag_source: Literal["manual", "ai"] = "manual"
    confirmed_at: datetime | None = None
    source_id: str | None = None


class FactorIn(BaseModel):
    demand_type_code: str
    candidate_id: str
    capabilities: list[CapabilityTagIn] = Field(default_factory=list)
    algo_version: int | None = Field(default=None, ge=1)


@router.post("/factor/score")
def factor_score(
    payload: FactorIn,
    session: Session = Depends(get_session),
    principal: Principal = Depends(get_principal),
) -> dict[str, object]:
    """Score one candidate and return the score together with its evidence."""
    require_permission(principal, PERM_MATCH_PAIRING_READ)
    candidate = Candidate(
        candidate_id=payload.candidate_id,
        capabilities=tuple(
            CapabilityTag(
                code=item.code,
                source_field=item.source_field,
                tag_source=item.tag_source,
                confirmed_at=item.confirmed_at,
                source_id=item.source_id,
            )
            for item in payload.capabilities
        ),
    )
    try:
        score: FactorScore = score_candidate(
            session,
            org_id=principal.org_id,
            site_id=principal.site_id,
            demand_type_code=payload.demand_type_code,
            candidate=candidate,
            algo_version=payload.algo_version,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "invalid_demand_type", "message": str(exc)}
        ) from exc
    return {"score": score.score, "evidence": score.to_evidence()}


__all__ = ["router", "get_session", "get_principal", "PermissionDenied"]
