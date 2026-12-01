"""Schema guarantees of ``match_pairing``: columns, constraints, soft delete."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from app.match.models import MatchPairing
from app.match.pairings import current_algo_version, load_pairings
from tests.support import ORG_ID, OTHER_SITE_ID, SITE_ID, seed

UNIFIED_COLUMNS = (
    "id",
    "org_id",
    "site_id",
    "created_at",
    "created_by",
    "updated_at",
    "deleted_at",
)


def _pairing(session, **overrides):
    values = {
        "org_id": ORG_ID,
        "site_id": SITE_ID,
        "demand_type_code": "demand_customer",
        "capability_code": "cap_channel_resource",
        "strength": Decimal("1.000"),
        "algo_version": 1,
        "created_by": "ops-supervisor-01",
    }
    values.update(overrides)
    return MatchPairing(**values)


def test_table_is_created_by_the_shipped_migration(session):
    columns = {column["name"] for column in inspect(session.get_bind()).get_columns("match_pairing")}
    assert set(UNIFIED_COLUMNS) <= columns
    assert {"demand_type_code", "capability_code", "strength", "algo_version"} <= columns
    assert len(columns) == 11


def test_unified_columns_are_present_and_not_nullable(session):
    inspector = inspect(session.get_bind())
    nullable = {
        column["name"]: column["nullable"]
        for column in inspector.get_columns("match_pairing")
    }
    for name in ("org_id", "site_id", "created_at", "created_by", "updated_at"):
        assert nullable[name] is False
    assert nullable["deleted_at"] is True  # soft delete only


def test_strength_is_numeric_with_three_decimals(session):
    inspector = inspect(session.get_bind())
    column = next(
        item for item in inspector.get_columns("match_pairing") if item["name"] == "strength"
    )
    if session.get_bind().dialect.name != "postgresql":
        pytest.skip("numeric typmod is a PostgreSQL detail")
    assert column["type"].precision == 4
    assert column["type"].scale == 3


def test_unique_constraint_rejects_a_duplicate_pair_in_one_version(session):
    session.add(_pairing(session))
    session.commit()
    session.add(_pairing(session))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_same_pair_is_allowed_in_a_new_version(session):
    session.add(_pairing(session, algo_version=1))
    session.add(_pairing(session, algo_version=2))
    session.commit()
    assert len(load_pairings(session, org_id=ORG_ID, site_id=SITE_ID, algo_version=2)) == 1


def test_same_pair_is_allowed_in_another_site(session):
    session.add(_pairing(session))
    session.add(_pairing(session, site_id=OTHER_SITE_ID))
    session.commit()
    assert len(load_pairings(session, org_id=ORG_ID, site_id=OTHER_SITE_ID)) == 1


def test_strength_above_one_is_rejected_by_the_check_constraint(session):
    session.add(_pairing(session, strength=Decimal("1.500")))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_zero_strength_is_rejected_by_the_check_constraint(session):
    session.add(_pairing(session, strength=Decimal("0.000")))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_algo_version_zero_is_rejected_by_the_check_constraint(session):
    session.add(_pairing(session, algo_version=0))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_defaults_fill_identity_audit_and_timestamps(session):
    row = _pairing(session)
    session.add(row)
    session.commit()
    session.refresh(row)
    assert isinstance(row.id, uuid.UUID)
    assert row.created_at is not None
    assert row.updated_at is not None
    assert row.deleted_at is None


def test_soft_deleted_rows_leave_the_current_version(session):
    seed(session)
    row = session.scalars(
        select(MatchPairing).where(MatchPairing.demand_type_code == "demand_funding")
    ).one()
    assert len(load_pairings(session, org_id=ORG_ID, site_id=SITE_ID)) == 11
    row.deleted_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
    session.commit()
    # ten live rows remain, but the raw row is still in the table for audit
    assert len(load_pairings(session, org_id=ORG_ID, site_id=SITE_ID)) == 10
    assert len(load_pairings(session, org_id=ORG_ID, site_id=SITE_ID, include_deleted=True)) == 11


def test_current_algo_version_is_zero_before_seeding(session):
    assert current_algo_version(session, org_id=ORG_ID, site_id=SITE_ID) == 0
    assert load_pairings(session, org_id=ORG_ID, site_id=SITE_ID) == []
