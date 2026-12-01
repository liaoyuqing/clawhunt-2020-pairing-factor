"""Versioned revision service for the pairing table.

Invariants enforced here:

* ``algo_version`` is derived from the data itself - the current version of an
  (org, site) is the greatest ``algo_version`` among its live rows, so no extra
  bookkeeping table can drift out of sync with the rows it points at.
* A revision never touches an existing version: the current rows are copied
  into ``algo_version + 1`` and the change is applied to the copy.
* Only an actor holding ``match.pairing.config`` may publish or retire.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import PERM_MATCH_PAIRING_CONFIG, Principal, require_permission
from app.core.fields import utcnow
from app.match.models import MatchPairing

CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
STRENGTH_QUANTUM = Decimal("0.001")


class PairingError(ValueError):
    """Base class for the four revision refusals."""


class InvalidCodeError(PairingError):
    pass


class InvalidStrengthError(PairingError):
    pass


class UnknownPairingError(PairingError):
    pass


class EmptyRevisionError(PairingError):
    pass


class NoOpRevisionError(PairingError):
    pass


def current_algo_version(
    session: Session, *, org_id: uuid.UUID, site_id: uuid.UUID
) -> int:
    """Greatest live ``algo_version`` for the tenant, 0 when the table is empty."""
    value = session.scalar(
        select(func.max(MatchPairing.algo_version)).where(
            MatchPairing.org_id == org_id,
            MatchPairing.site_id == site_id,
            MatchPairing.deleted_at.is_(None),
        )
    )
    return int(value or 0)


def list_versions(
    session: Session, *, org_id: uuid.UUID, site_id: uuid.UUID
) -> list[int]:
    """Every live version ascending; a retired version drops out of the list."""
    rows = session.scalars(
        select(MatchPairing.algo_version)
        .where(
            MatchPairing.org_id == org_id,
            MatchPairing.site_id == site_id,
            MatchPairing.deleted_at.is_(None),
        )
        .distinct()
        .order_by(MatchPairing.algo_version)
    ).all()
    return [int(value) for value in rows]


def load_pairings(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    algo_version: int | None = None,
    include_deleted: bool = False,
) -> list[MatchPairing]:
    """Rows of one version (default: the current one), ordered for stable output."""
    version = algo_version if algo_version is not None else current_algo_version(
        session, org_id=org_id, site_id=site_id
    )
    if version <= 0:
        return []
    statement = select(MatchPairing).where(
        MatchPairing.org_id == org_id,
        MatchPairing.site_id == site_id,
        MatchPairing.algo_version == version,
    )
    if not include_deleted:
        statement = statement.where(MatchPairing.deleted_at.is_(None))
    statement = statement.order_by(
        MatchPairing.demand_type_code, MatchPairing.capability_code
    )
    return list(session.scalars(statement).all())


def pairing_strengths(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    algo_version: int,
) -> dict[tuple[str, str], Decimal]:
    """(demand, capability) -> strength for one version; the factor reads this."""
    rows = load_pairings(
        session, org_id=org_id, site_id=site_id, algo_version=algo_version
    )
    return {
        (row.demand_type_code, row.capability_code): Decimal(row.strength)
        for row in rows
    }


@dataclass(frozen=True)
class PairingChange:
    """One intended edit; ``strength=None`` retires the pair in the new version."""

    demand_type_code: str
    capability_code: str
    strength: Decimal | None


@dataclass(frozen=True)
class PublishResult:
    previous_algo_version: int
    algo_version: int
    added: int
    updated: int
    retired: int
    total: int


@dataclass(frozen=True)
class RetireResult:
    retired_version: int
    rows_soft_deleted: int
    current_algo_version: int


def _check_code(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidCodeError(f"{field_name} must be a non-empty string")
    code = value.strip()
    if not CODE_PATTERN.match(code):
        raise InvalidCodeError(
            f"{field_name} must match {CODE_PATTERN.pattern}: got {code!r}"
        )
    return code


def _check_strength(value: Decimal | float | str) -> Decimal:
    try:
        strength = Decimal(str(value)).quantize(STRENGTH_QUANTUM, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError) as exc:
        raise InvalidStrengthError(f"strength is not a decimal: {value!r}") from exc
    if strength <= 0 or strength > 1:
        raise InvalidStrengthError(f"strength must satisfy 0 < s <= 1: got {strength}")
    return strength


def publish_revision(
    session: Session,
    *,
    principal: Principal,
    changes: list[PairingChange],
    now: datetime | None = None,
) -> PublishResult:
    """Copy the current version into ``current + 1`` and apply ``changes`` there."""
    require_permission(principal, PERM_MATCH_PAIRING_CONFIG)
    org_id, site_id = principal.org_id, principal.site_id
    current = current_algo_version(session, org_id=org_id, site_id=site_id)
    if current == 0:
        raise EmptyRevisionError("no live pairing version to revise; seed version 1 first")
    if not changes:
        raise EmptyRevisionError("a revision needs at least one change")
    base = pairing_strengths(
        session, org_id=org_id, site_id=site_id, algo_version=current
    )
    staged = dict(base)
    added = updated = retired = 0
    seen: set[tuple[str, str]] = set()
    for change in changes:
        demand = _check_code(change.demand_type_code, "demand_type_code")
        capability = _check_code(change.capability_code, "capability_code")
        key = (demand, capability)
        if key in seen:
            raise PairingError(f"duplicate change for {demand} -> {capability}")
        seen.add(key)
        if change.strength is None:
            if key not in staged:
                raise UnknownPairingError(
                    f"cannot retire unknown pair {demand} -> {capability}"
                )
            del staged[key]
            retired += 1
            continue
        strength = _check_strength(change.strength)
        if key in staged:
            if staged[key] != strength:
                updated += 1
            staged[key] = strength
        else:
            staged[key] = strength
            added += 1
    if not staged:
        raise EmptyRevisionError("a revision cannot leave the table empty")
    if staged == base:
        raise NoOpRevisionError("the revision does not change any strength")
    new_version = current + 1
    stamp = now or utcnow()
    for (demand, capability), strength in sorted(staged.items()):
        session.add(
            MatchPairing(
                org_id=org_id,
                site_id=site_id,
                demand_type_code=demand,
                capability_code=capability,
                strength=strength,
                algo_version=new_version,
                created_by=principal.actor_id,
                created_at=stamp,
                updated_at=stamp,
            )
        )
    session.flush()
    return PublishResult(
        previous_algo_version=current,
        algo_version=new_version,
        added=added,
        updated=updated,
        retired=retired,
        total=len(staged),
    )


def retire_algo_version(
    session: Session,
    *,
    principal: Principal,
    algo_version: int,
    now: datetime | None = None,
) -> RetireResult:
    """Soft-delete one whole live version (rollback to the previous one).

    Only allowed for the current version: it is the emergency rollback path,
    so the table never ends up with a hole in the middle of its history.
    """
    require_permission(principal, PERM_MATCH_PAIRING_CONFIG)
    org_id, site_id = principal.org_id, principal.site_id
    current = current_algo_version(session, org_id=org_id, site_id=site_id)
    if algo_version != current:
        raise UnknownPairingError(
            f"only the current version ({current}) can be retired, got {algo_version}"
        )
    rows = load_pairings(
        session, org_id=org_id, site_id=site_id, algo_version=algo_version
    )
    stamp = now or utcnow()
    for row in rows:
        row.deleted_at = stamp
    session.flush()
    remaining = current_algo_version(session, org_id=org_id, site_id=site_id)
    return RetireResult(
        retired_version=algo_version,
        rows_soft_deleted=len(rows),
        current_algo_version=remaining,
    )
