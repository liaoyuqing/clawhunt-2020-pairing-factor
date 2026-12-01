"""HTTP surface: GET /api/match/pairings plus the write and score endpoints.

Every request carries the gateway-signed ``X-Principal`` header; the tests sign
it with the same helper the gateway would use, so the role in the signature is
the role the endpoints see.
"""
from __future__ import annotations

import pytest

from app.core.auth import ROLE_MEMBER, ROLE_OPS_SUPERVISOR
from tests.support import ACTOR, MEMBER, signed_headers, seed


@pytest.fixture()
def ops_headers() -> dict[str, str]:
    return signed_headers(ACTOR, ROLE_OPS_SUPERVISOR)


@pytest.fixture()
def member_headers() -> dict[str, str]:
    return signed_headers(MEMBER, ROLE_MEMBER)


def test_health_endpoint(api_client):
    response = api_client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_get_pairings_returns_the_current_version(session, api_client, member_headers):
    seed(session)
    response = api_client.get("/api/match/pairings", headers=member_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["algo_version"] == 1
    assert body["is_current"] is True
    assert body["count"] == 11
    assert body["available_versions"] == [1]
    pairs = {(item["demand_type_code"], item["capability_code"]) for item in body["items"]}
    assert ("demand_customer", "cap_channel_resource") in pairs
    assert ("demand_overseas", "cap_professional_service") in pairs
    assert len(pairs) == 11


def test_get_pairings_is_sorted_and_typed(session, api_client, member_headers):
    seed(session)
    items = api_client.get("/api/match/pairings", headers=member_headers).json()["items"]
    keys = [(item["demand_type_code"], item["capability_code"]) for item in items]
    assert keys == sorted(keys)
    assert {item["strength"] for item in items} == {1.0, 0.5}


def test_get_pairings_requires_a_signed_principal(api_client):
    response = api_client.get("/api/match/pairings")
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "not_authenticated"


def test_get_pairings_unknown_version_is_404(session, api_client, member_headers):
    seed(session)
    response = api_client.get("/api/match/pairings?algo_version=9", headers=member_headers)
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "version_not_found"


def test_publish_as_supervisor_creates_version_two(session, api_client, ops_headers):
    seed(session)
    payload = {
        "changes": [
            {"demand_type_code": "demand_customer", "capability_code": "cap_talent", "strength": 0.5}
        ]
    }
    response = api_client.post("/api/match/pairings", json=payload, headers=ops_headers)
    assert response.status_code == 201
    body = response.json()
    assert body["previous_algo_version"] == 1
    assert body["algo_version"] == 2
    assert body["added"] == 1
    current = api_client.get("/api/match/pairings", headers=ops_headers).json()
    assert current["algo_version"] == 2
    assert current["count"] == 12
    old = api_client.get("/api/match/pairings?algo_version=1", headers=ops_headers).json()
    assert old["count"] == 11
    assert old["is_current"] is False


def test_publish_as_member_is_forbidden(session, api_client, member_headers):
    seed(session)
    payload = {
        "changes": [
            {"demand_type_code": "demand_funding", "capability_code": "cap_funding", "strength": 0.9}
        ]
    }
    response = api_client.post("/api/match/pairings", json=payload, headers=member_headers)
    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"
    assert response.json()["permission"] == "match.pairing.config"


def test_publish_with_bad_strength_is_422(session, api_client, ops_headers):
    seed(session)
    payload = {
        "changes": [
            {"demand_type_code": "demand_funding", "capability_code": "cap_funding", "strength": 1.4}
        ]
    }
    response = api_client.post("/api/match/pairings", json=payload, headers=ops_headers)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_change"


def test_retire_version_endpoint_rolls_back(session, api_client, ops_headers):
    seed(session)
    api_client.post(
        "/api/match/pairings",
        json={"changes": [{"demand_type_code": "demand_tech", "capability_code": "cap_talent", "strength": 0.5}]},
        headers=ops_headers,
    )
    response = api_client.delete("/api/match/pairings/versions/2", headers=ops_headers)
    assert response.status_code == 200
    assert response.json()["current_algo_version"] == 1
    current = api_client.get("/api/match/pairings", headers=ops_headers).json()
    assert current["algo_version"] == 1
    assert current["count"] == 11


def test_factor_endpoint_returns_score_and_evidence(session, api_client, member_headers):
    seed(session)
    payload = {
        "demand_type_code": "demand_customer",
        "candidate_id": "supply-demo-01",
        "capabilities": [
            {
                "code": "cap_brand_communication",
                "source_field": "supply_item.capability",
                "tag_source": "manual",
                "confirmed_at": "2026-11-20T09:30:00+00:00",
                "source_id": "supply-demo-01",
            }
        ],
    }
    response = api_client.post("/api/match/factor/score", json=payload, headers=member_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["score"] == 0.5
    evidence = body["evidence"]
    assert evidence["capability_code"] == "cap_brand_communication"
    assert evidence["source_field"] == "supply_item.capability"
    assert evidence["confirmed_at"].startswith("2026-11-20T09:30:00")


def test_factor_endpoint_ignores_unconfirmed_ai_tag(session, api_client, member_headers):
    seed(session)
    payload = {
        "demand_type_code": "demand_customer",
        "candidate_id": "company-demo-01",
        "capabilities": [
            {
                "code": "cap_channel_resource",
                "source_field": "company.tags.capability",
                "tag_source": "ai",
                "confirmed_at": None,
            }
        ],
    }
    response = api_client.post("/api/match/factor/score", json=payload, headers=member_headers)
    assert response.status_code == 200
    assert response.json()["score"] == 0.0
    assert response.json()["evidence"]["skipped_unconfirmed_tags"] == 1


def test_factor_endpoint_rejects_a_malformed_demand_code(session, api_client, member_headers):
    seed(session)
    payload = {"demand_type_code": "Demand Customer", "candidate_id": "x", "capabilities": []}
    response = api_client.post("/api/match/factor/score", json=payload, headers=member_headers)
    assert response.status_code == 422