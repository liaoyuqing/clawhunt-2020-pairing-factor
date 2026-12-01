"""The first draft of the pairing table must match the ticket word for word."""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.match.models import MatchPairing
from app.match.pairings import current_algo_version, pairing_strengths
from app.match.seed import (
    EXPECTED_SEED_COUNT,
    SEED_ALGO_VERSION,
    SEED_PAIRINGS,
    seed_pairings,
)
from tests.support import (
    ACTOR,
    ORG_ID,
    OTHER_SITE_ID,
    SITE_ID,
    rows_of,
    seed,
    strength_map,
)

EXPECTED = {
    ("demand_customer", "cap_channel_resource"): 1.0,
    ("demand_customer", "cap_brand_communication"): 0.5,
    ("demand_channel", "cap_channel_resource"): 1.0,
    ("demand_funding", "cap_funding"): 1.0,
    ("demand_tech", "cap_product_tech"): 1.0,
    ("demand_talent", "cap_talent"): 1.0,
    ("demand_venue", "cap_venue_space"): 1.0,
    ("demand_policy", "cap_government_relation"): 1.0,
    ("demand_policy", "cap_professional_service"): 0.5,
    ("demand_overseas", "cap_channel_resource"): 0.5,
    ("demand_overseas", "cap_professional_service"): 0.5,
}


def test_seed_table_contains_exactly_the_eleven_requested_pairs():
    assert EXPECTED_SEED_COUNT == 11
    assert set(EXPECTED) == {
        (item.demand_type_code, item.capability_code) for item in SEED_PAIRINGS
    }


def test_seed_strength_per_pair_is_the_requested_one():
    for item in SEED_PAIRINGS:
        expected = EXPECTED[(item.demand_type_code, item.capability_code)]
        assert float(item.strength) == pytest.approx(expected)


def test_seed_inserts_all_rows_at_version_one(session):
    result = seed(session)
    assert result.inserted == 11
    assert result.algo_version == SEED_ALGO_VERSION == 1
    assert current_algo_version(session, org_id=ORG_ID, site_id=SITE_ID) == 1
    assert len(rows_of(session, algo_version=1)) == 11


def test_seeded_strengths_read_back_from_the_database(session):
    seed(session)
    stored = strength_map(rows_of(session, algo_version=1))
    assert stored == pytest.approx(EXPECTED)
    assert pairing_strengths(
        session, org_id=ORG_ID, site_id=SITE_ID, algo_version=1
    ) == {key: Decimal(str(value)) for key, value in EXPECTED.items()}


def test_customer_demand_has_one_primary_and_one_secondary_pair(session):
    seed(session)
    pairs = {
        row.capability_code: float(row.strength)
        for row in rows_of(session, algo_version=1)
        if row.demand_type_code == "demand_customer"
    }
    assert pairs == {"cap_channel_resource": 1.0, "cap_brand_communication": 0.5}


def test_policy_demand_has_government_primary_and_service_secondary(session):
    seed(session)
    pairs = {
        row.capability_code: float(row.strength)
        for row in rows_of(session, algo_version=1)
        if row.demand_type_code == "demand_policy"
    }
    assert pairs == {"cap_government_relation": 1.0, "cap_professional_service": 0.5}


def test_overseas_demand_has_two_secondary_pairs(session):
    seed(session)
    pairs = {
        row.capability_code: float(row.strength)
        for row in rows_of(session, algo_version=1)
        if row.demand_type_code == "demand_overseas"
    }
    assert pairs == {"cap_channel_resource": 0.5, "cap_professional_service": 0.5}


@pytest.mark.parametrize(
    "demand, capability",
    [
        ("demand_channel", "cap_channel_resource"),
        ("demand_funding", "cap_funding"),
        ("demand_tech", "cap_product_tech"),
        ("demand_talent", "cap_talent"),
        ("demand_venue", "cap_venue_space"),
    ],
)
def test_single_pair_demands_are_primary(session, demand, capability):
    seed(session)
    assert pairing_strengths(
        session, org_id=ORG_ID, site_id=SITE_ID, algo_version=1
    )[(demand, capability)] == Decimal("1.000")


def test_seed_is_idempotent(session):
    first = seed(session)
    second = seed_pairings(session, org_id=ORG_ID, site_id=SITE_ID, actor=ACTOR)
    session.commit()
    assert first.inserted == 11
    assert second.inserted == 0
    assert second.existing == 11
    assert len(rows_of(session, algo_version=1)) == 11


def test_every_seed_row_records_the_actor(session):
    seed(session)
    assert {row.created_by for row in rows_of(session, algo_version=1)} == {ACTOR}


def test_seed_is_per_tenant(session):
    seed(session)
    seed(session, site_id=OTHER_SITE_ID)
    assert len(rows_of(session, site_id=OTHER_SITE_ID)) == 11
    assert len(rows_of(session)) == 11


def test_seed_refuses_to_backfill_an_older_version_after_a_revision(session):
    seed(session)
    session.add(
        MatchPairing(
            org_id=ORG_ID,
            site_id=SITE_ID,
            demand_type_code="demand_customer",
            capability_code="cap_talent",
            strength=Decimal("0.500"),
            algo_version=2,
            created_by=ACTOR,
        )
    )
    session.commit()
    with pytest.raises(ValueError):
        seed_pairings(session, org_id=ORG_ID, site_id=SITE_ID, actor=ACTOR, algo_version=1)
