"""Revision semantics: copy-on-write versions, AC4 in particular."""
from __future__ import annotations

import pytest
from decimal import Decimal
from sqlalchemy import func, select

from app.core.auth import PermissionDenied
from app.match.models import MatchPairing
from app.match.pairings import (
    EmptyRevisionError,
    InvalidCodeError,
    InvalidStrengthError,
    NoOpRevisionError,
    PairingChange,
    UnknownPairingError,
    current_algo_version,
    list_versions,
    load_pairings,
    pairing_strengths,
    publish_revision,
    retire_algo_version,
)
from tests.support import (
    ORG_ID,
    OTHER_SITE_ID,
    SITE_ID,
    member_principal,
    ops_principal,
    rows_of,
    seed,
    strength_map,
)


def _count_version(session, algo_version: int, *, include_deleted: bool = True) -> int:
    statement = select(func.count()).select_from(MatchPairing).where(
        MatchPairing.org_id == ORG_ID,
        MatchPairing.site_id == SITE_ID,
        MatchPairing.algo_version == algo_version,
    )
    if not include_deleted:
        statement = statement.where(MatchPairing.deleted_at.is_(None))
    return int(session.scalar(statement) or 0)


def test_publish_copies_the_current_version_into_the_next_one(session):
    seed(session)
    result = publish_revision(
        session,
        principal=ops_principal(),
        changes=[PairingChange("demand_customer", "cap_talent", Decimal("0.500"))],
    )
    session.commit()
    assert result.previous_algo_version == 1
    assert result.algo_version == 2
    assert result.added == 1
    assert result.updated == 0
    assert result.retired == 0
    assert result.total == 12
    assert len(rows_of(session, algo_version=2)) == 12


def test_ac4_modifying_the_table_increments_algo_version_by_one(session):
    seed(session)
    before = current_algo_version(session, org_id=ORG_ID, site_id=SITE_ID)
    publish_revision(
        session,
        principal=ops_principal(),
        changes=[PairingChange("demand_funding", "cap_funding", Decimal("0.800"))],
    )
    session.commit()
    after = current_algo_version(session, org_id=ORG_ID, site_id=SITE_ID)
    assert (before, after) == (1, 2)
    assert after == before + 1


def test_ac4_previous_version_rows_are_not_touched(session):
    seed(session)
    before_rows = rows_of(session, algo_version=1)
    before_snapshot = strength_map(before_rows)
    ids_before = {row.id for row in before_rows}
    publish_revision(
        session,
        principal=ops_principal(),
        changes=[
            PairingChange("demand_funding", "cap_funding", Decimal("0.800")),
            PairingChange("demand_customer", "cap_brand_communication", None),
        ],
    )
    session.commit()
    after_rows = rows_of(session, algo_version=1)
    assert len(after_rows) == len(before_rows) == 11
    assert {row.id for row in after_rows} == ids_before
    assert strength_map(after_rows) == before_snapshot
    assert _count_version(session, 1) == 11


def test_old_version_stays_readable_through_the_repository(session):
    seed(session)
    publish_revision(
        session,
        principal=ops_principal(),
        changes=[PairingChange("demand_funding", "cap_funding", Decimal("0.800"))],
    )
    session.commit()
    old = pairing_strengths(session, org_id=ORG_ID, site_id=SITE_ID, algo_version=1)
    new = pairing_strengths(session, org_id=ORG_ID, site_id=SITE_ID, algo_version=2)
    assert old[("demand_funding", "cap_funding")] == Decimal("1.000")
    assert new[("demand_funding", "cap_funding")] == Decimal("0.800")
    assert list_versions(session, org_id=ORG_ID, site_id=SITE_ID) == [1, 2]


def test_revision_can_retire_a_pair_in_the_new_version_only(session):
    seed(session)
    result = publish_revision(
        session,
        principal=ops_principal(),
        changes=[PairingChange("demand_overseas", "cap_channel_resource", None)],
    )
    session.commit()
    assert result.retired == 1
    assert result.total == 10
    assert len(rows_of(session, algo_version=2)) == 10
    assert len(rows_of(session, algo_version=1)) == 11


def test_noop_revision_is_refused_to_avoid_version_churn(session):
    seed(session)
    with pytest.raises(NoOpRevisionError):
        publish_revision(
            session,
            principal=ops_principal(),
            changes=[PairingChange("demand_funding", "cap_funding", Decimal("1.000"))],
        )
    session.rollback()
    assert current_algo_version(session, org_id=ORG_ID, site_id=SITE_ID) == 1


def test_empty_change_list_is_refused(session):
    seed(session)
    with pytest.raises(EmptyRevisionError):
        publish_revision(session, principal=ops_principal(), changes=[])
    session.rollback()


def test_revision_without_a_base_version_is_refused(session):
    with pytest.raises(EmptyRevisionError):
        publish_revision(
            session,
            principal=ops_principal(),
            changes=[PairingChange("demand_funding", "cap_funding", None)],
        )
    session.rollback()


def test_duplicate_change_in_one_revision_is_refused(session):
    seed(session)
    with pytest.raises(ValueError):
        publish_revision(
            session,
            principal=ops_principal(),
            changes=[
                PairingChange("demand_funding", "cap_funding", Decimal("0.700")),
                PairingChange("demand_funding", "cap_funding", Decimal("0.900")),
            ],
        )
    session.rollback()


def test_invalid_code_is_refused(session):
    seed(session)
    with pytest.raises(InvalidCodeError):
        publish_revision(
            session,
            principal=ops_principal(),
            changes=[PairingChange("Demand Funding", "cap_funding", Decimal("0.5"))],
        )
    session.rollback()


def test_out_of_range_strength_is_refused(session):
    seed(session)
    for bad in (Decimal("0"), Decimal("1.200"), Decimal("-0.500")):
        with pytest.raises(InvalidStrengthError):
            publish_revision(
                session,
                principal=ops_principal(),
                changes=[PairingChange("demand_funding", "cap_funding", bad)],
            )
        session.rollback()


def test_retiring_an_unknown_pair_is_refused(session):
    seed(session)
    with pytest.raises(UnknownPairingError):
        publish_revision(
            session,
            principal=ops_principal(),
            changes=[PairingChange("demand_tech", "cap_talent", None)],
        )
    session.rollback()


def test_member_cannot_publish_a_revision(session):
    seed(session)
    with pytest.raises(PermissionDenied):
        publish_revision(
            session,
            principal=member_principal(),
            changes=[PairingChange("demand_funding", "cap_funding", Decimal("0.900"))],
        )
    session.rollback()
    assert current_algo_version(session, org_id=ORG_ID, site_id=SITE_ID) == 1


def test_retiring_the_current_version_rolls_back_to_the_previous_one(session):
    seed(session)
    publish_revision(
        session,
        principal=ops_principal(),
        changes=[PairingChange("demand_customer", "cap_talent", Decimal("0.500"))],
    )
    session.commit()
    result = retire_algo_version(session, principal=ops_principal(), algo_version=2)
    session.commit()
    assert result.rows_soft_deleted == 12
    assert result.current_algo_version == 1
    assert len(rows_of(session, algo_version=1)) == 11
    # the retired rows stay in the table for audit, only soft deleted
    assert _count_version(session, 2) == 12
    assert _count_version(session, 2, include_deleted=False) == 0


def test_only_the_current_version_can_be_retired(session):
    seed(session)
    publish_revision(
        session,
        principal=ops_principal(),
        changes=[PairingChange("demand_customer", "cap_talent", Decimal("0.500"))],
    )
    session.commit()
    with pytest.raises(UnknownPairingError):
        retire_algo_version(session, principal=ops_principal(), algo_version=1)
    session.rollback()


def test_member_cannot_retire_a_version(session):
    seed(session)
    with pytest.raises(PermissionDenied):
        retire_algo_version(session, principal=member_principal(), algo_version=1)
    session.rollback()


def test_revisions_are_isolated_between_sites(session):
    seed(session)
    seed(session, site_id=OTHER_SITE_ID)
    publish_revision(
        session,
        principal=ops_principal(site_id=OTHER_SITE_ID),
        changes=[PairingChange("demand_customer", "cap_talent", Decimal("0.500"))],
    )
    session.commit()
    assert current_algo_version(session, org_id=ORG_ID, site_id=OTHER_SITE_ID) == 2
    assert current_algo_version(session, org_id=ORG_ID, site_id=SITE_ID) == 1
