"""The complementary-fit factor: ten cases, evidence, unconfirmed AI tags."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from app.match.factor import (
    SOURCE_COMPANY_TAGS,
    SOURCE_SUPPLY_ITEM,
    Candidate,
    CapabilityTag,
    score_candidate,
    score_candidates,
)
from app.match.pairings import PairingChange, publish_revision
from app.match.stubs import (
    CompanyStub,
    CompanyTagStub,
    SupplyItemStub,
    candidate_from_company,
    candidate_from_supply_item,
)
from tests.support import (
    CONFIRMED_AT,
    FACTOR_CASES,
    ORG_ID,
    SITE_ID,
    candidate_for,
    ops_principal,
    seed,
)


@pytest.fixture()
def seeded(session):
    seed(session)
    return session


@pytest.mark.parametrize(
    "case",
    FACTOR_CASES,
    ids=[f"case{case.case_id}-{case.demand_type_code}" for case in FACTOR_CASES],
)
def test_ac1_ten_fictional_pairs_score_as_expected(seeded, case):
    score = score_candidate(
        seeded,
        org_id=ORG_ID,
        site_id=SITE_ID,
        demand_type_code=case.demand_type_code,
        candidate=candidate_for(case),
    )
    assert score.score == pytest.approx(case.expected)
    assert score.algo_version == 1
    if case.expected == 0.0:
        assert score.matched == ()
    else:
        assert score.top is not None
        assert score.top.capability_code == case.capability_code


def test_ac1_expected_values_cover_the_three_tiers():
    assert {case.expected for case in FACTOR_CASES} == {0.0, 0.5, 1.0}
    assert len(FACTOR_CASES) == 10


def test_ac2_unconfirmed_ai_tag_does_not_participate(seeded):
    candidate = Candidate(
        candidate_id="company-ai-01",
        capabilities=(
            CapabilityTag(
                code="cap_channel_resource",
                source_field=SOURCE_COMPANY_TAGS,
                tag_source="ai",
                confirmed_at=None,
                source_id="company-ai-01",
            ),
        ),
    )
    score = score_candidate(
        seeded,
        org_id=ORG_ID,
        site_id=SITE_ID,
        demand_type_code="demand_customer",
        candidate=candidate,
    )
    assert score.score == 0.0
    assert score.matched == ()
    assert len(score.skipped) == 1
    assert score.to_evidence()["skipped_unconfirmed_tags"] == 1


def test_ac2_same_tag_scores_one_after_confirmation(seeded):
    confirmed = Candidate(
        candidate_id="company-ai-01",
        capabilities=(
            CapabilityTag(
                code="cap_channel_resource",
                source_field=SOURCE_COMPANY_TAGS,
                tag_source="ai",
                confirmed_at=CONFIRMED_AT,
                source_id="company-ai-01",
            ),
        ),
    )
    score = score_candidate(
        seeded,
        org_id=ORG_ID,
        site_id=SITE_ID,
        demand_type_code="demand_customer",
        candidate=confirmed,
    )
    assert score.score == 1.0
    assert score.top is not None
    assert score.top.tag_source == "ai"
    assert score.skipped == ()


def test_manual_tag_counts_without_a_confirmation_timestamp(seeded):
    candidate = Candidate(
        candidate_id="supply-manual-01",
        capabilities=(
            CapabilityTag(
                code="cap_funding",
                source_field=SOURCE_SUPPLY_ITEM,
                tag_source="manual",
            ),
        ),
    )
    score = score_candidate(
        seeded,
        org_id=ORG_ID,
        site_id=SITE_ID,
        demand_type_code="demand_funding",
        candidate=candidate,
    )
    assert score.score == 1.0


def test_ac3_evidence_carries_pair_codes_field_path_and_confirmed_at(seeded):
    case = FACTOR_CASES[0]
    score = score_candidate(
        seeded,
        org_id=ORG_ID,
        site_id=SITE_ID,
        demand_type_code=case.demand_type_code,
        candidate=candidate_for(case),
    )
    evidence = score.to_evidence()
    for key in ("demand_type_code", "capability_code", "source_field", "confirmed_at"):
        assert evidence[key], f"evidence[{key}] must not be empty"
    assert evidence["demand_type_code"] == "demand_customer"
    assert evidence["capability_code"] == "cap_channel_resource"
    assert evidence["source_field"] == SOURCE_SUPPLY_ITEM
    parsed = datetime.fromisoformat(evidence["confirmed_at"])
    assert parsed == CONFIRMED_AT
    assert evidence["algo_version"] == 1
    assert evidence["score"] == 1.0


def test_evidence_of_a_company_tag_points_at_the_profile_array(seeded):
    case = [case for case in FACTOR_CASES if case.source == SOURCE_COMPANY_TAGS][0]
    score = score_candidate(
        seeded,
        org_id=ORG_ID,
        site_id=SITE_ID,
        demand_type_code=case.demand_type_code,
        candidate=candidate_for(case),
    )
    assert score.to_evidence()["source_field"] == "company.tags.capability"
    assert score.to_evidence()["source_id"] == f"company-{case.case_id:02d}"


def test_strongest_pair_wins_and_all_hits_are_listed(seeded):
    candidate = Candidate(
        candidate_id="supply-mixed-01",
        capabilities=(
            CapabilityTag("cap_brand_communication", SOURCE_SUPPLY_ITEM, confirmed_at=CONFIRMED_AT),
            CapabilityTag("cap_channel_resource", SOURCE_SUPPLY_ITEM, confirmed_at=CONFIRMED_AT),
            CapabilityTag("cap_talent", SOURCE_SUPPLY_ITEM, confirmed_at=CONFIRMED_AT),
        ),
    )
    score = score_candidate(
        seeded,
        org_id=ORG_ID,
        site_id=SITE_ID,
        demand_type_code="demand_customer",
        candidate=candidate,
    )
    assert score.score == 1.0
    assert [hit.capability_code for hit in score.matched] == [
        "cap_channel_resource",
        "cap_brand_communication",
    ]
    assert [hit.strength for hit in score.matched] == [Decimal("1.000"), Decimal("0.500")]


def test_unknown_demand_type_scores_zero_with_empty_evidence(seeded):
    score = score_candidate(
        seeded,
        org_id=ORG_ID,
        site_id=SITE_ID,
        demand_type_code="demand_franchise",
        candidate=Candidate("supply-01", (CapabilityTag("cap_funding", SOURCE_SUPPLY_ITEM),)),
    )
    assert score.score == 0.0
    evidence = score.to_evidence()
    assert evidence["demand_type_code"] == "demand_franchise"
    assert evidence["capability_code"] is None
    assert evidence["source_field"] is None


def test_empty_table_scores_zero_instead_of_raising(session):
    score = score_candidate(
        session,
        org_id=ORG_ID,
        site_id=SITE_ID,
        demand_type_code="demand_customer",
        candidate=Candidate("supply-01", (CapabilityTag("cap_channel_resource", SOURCE_SUPPLY_ITEM),)),
    )
    assert score.score == 0.0
    assert score.algo_version == 0


def test_scoring_pins_to_the_requested_version(seeded):
    candidate = Candidate(
        "supply-01", (CapabilityTag("cap_funding", SOURCE_SUPPLY_ITEM, confirmed_at=CONFIRMED_AT),)
    )
    publish_revision(
        seeded,
        principal=ops_principal(),
        changes=[PairingChange("demand_funding", "cap_funding", Decimal("0.750"))],
    )
    seeded.commit()
    at_v1 = score_candidate(
        seeded,
        org_id=ORG_ID,
        site_id=SITE_ID,
        demand_type_code="demand_funding",
        candidate=candidate,
        algo_version=1,
    )
    at_v2 = score_candidate(
        seeded,
        org_id=ORG_ID,
        site_id=SITE_ID,
        demand_type_code="demand_funding",
        candidate=candidate,
    )
    assert at_v1.score == 1.0
    assert at_v2.score == pytest.approx(0.75)
    assert at_v2.algo_version == 2


def test_supply_item_stub_maps_its_capability(seeded):
    item = SupplyItemStub(
        id="supply-900",
        capability="cap_venue_space",
        published_at=CONFIRMED_AT,
    )
    score = score_candidate(
        seeded,
        org_id=ORG_ID,
        site_id=SITE_ID,
        demand_type_code="demand_venue",
        candidate=candidate_from_supply_item(item),
    )
    assert score.score == 1.0
    assert score.to_evidence()["source_field"] == "supply_item.capability"
    assert score.to_evidence()["source_id"] == "supply-900"


def test_company_stub_maps_confirmed_tags_only(seeded):
    company = CompanyStub(
        id="company-777",
        name="虚构会员企业",
        tags=(
            CompanyTagStub("cap_talent", source="ai", confirmed_at=CONFIRMED_AT),
            CompanyTagStub("cap_venue_space", source="ai", confirmed_at=None),
        ),
    )
    score = score_candidate(
        seeded,
        org_id=ORG_ID,
        site_id=SITE_ID,
        demand_type_code="demand_talent",
        candidate=candidate_from_company(company),
    )
    assert score.score == 1.0
    assert score.to_evidence()["source_field"] == "company.tags.capability"
    assert len(score.skipped) == 1


def test_batch_scoring_sorts_by_score_then_candidate(seeded):
    candidates = [
        Candidate("a-low", (CapabilityTag("cap_brand_communication", SOURCE_SUPPLY_ITEM),)),
        Candidate("b-high", (CapabilityTag("cap_channel_resource", SOURCE_SUPPLY_ITEM),)),
        Candidate("c-none", (CapabilityTag("cap_talent", SOURCE_SUPPLY_ITEM),)),
    ]
    scores = score_candidates(
        seeded,
        org_id=ORG_ID,
        site_id=SITE_ID,
        demand_type_code="demand_customer",
        candidates=candidates,
    )
    assert [score.candidate_id for score in scores] == ["b-high", "a-low", "c-none"]
    assert [score.score for score in scores] == [1.0, 0.5, 0.0]


def test_invalid_demand_code_is_rejected(seeded):
    with pytest.raises(ValueError):
        score_candidate(
            seeded,
            org_id=ORG_ID,
            site_id=SITE_ID,
            demand_type_code="Demand Customer",
            candidate=Candidate("x", ()),
        )


def test_score_is_isolated_between_orgs(session):
    seed(session)
    score = score_candidate(
        session,
        org_id=uuid.UUID("55555555-5555-4555-8555-555555555555"),
        site_id=SITE_ID,
        demand_type_code="demand_customer",
        candidate=Candidate("supply-01", (CapabilityTag("cap_channel_resource", SOURCE_SUPPLY_ITEM),)),
    )
    assert score.score == 0.0
