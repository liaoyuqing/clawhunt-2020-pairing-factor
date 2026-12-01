"""Signed caller identity: fail-closed checks the gateway relies on."""
from __future__ import annotations

import time

import pytest

from app.core.auth import ROLE_MEMBER, ROLE_OPS_SUPERVISOR
from app.core.identity import (
    ConfigError,
    HEADER_NAME,
    IdentityError,
    sign_principal,
    verify_principal,
)
from app.main import create_app
from tests.support import ACTOR, IDENTITY_KEY, MEMBER, ORG_ID, SITE_ID, signed_headers


def test_signed_header_roundtrips_to_an_identity():
    value = sign_principal(ACTOR, ROLE_OPS_SUPERVISOR, key=IDENTITY_KEY)
    identity = verify_principal(value, key=IDENTITY_KEY)
    assert identity.agent_id == ACTOR
    assert identity.role == ROLE_OPS_SUPERVISOR
    assert identity.issued_at > 0


def test_signed_supervisor_is_accepted(api_client):
    response = api_client.get("/api/match/pairings", headers=signed_headers())
    assert response.status_code == 200


def test_missing_principal_header_is_401(api_client):
    headers = {"X-Org-Id": str(ORG_ID), "X-Site-Id": str(SITE_ID)}
    response = api_client.get("/api/match/pairings", headers=headers)
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "not_authenticated"


def test_wrong_signature_is_401(api_client):
    headers = signed_headers()
    agent_id, role, issued_at, _ = headers[HEADER_NAME].split(".")
    headers[HEADER_NAME] = ".".join((agent_id, role, issued_at, "0" * 64))
    response = api_client.get("/api/match/pairings", headers=headers)
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "bad_signature"


def test_tampered_role_cannot_escalate(api_client):
    """A member may not rewrite the role field: the signature no longer matches."""
    headers = signed_headers(MEMBER, ROLE_MEMBER)
    agent_id, _role, issued_at, signature = headers[HEADER_NAME].split(".")
    headers[HEADER_NAME] = ".".join((agent_id, ROLE_OPS_SUPERVISOR, issued_at, signature))
    payload = {
        "changes": [
            {"demand_type_code": "demand_funding", "capability_code": "cap_funding", "strength": 0.9}
        ]
    }
    response = api_client.post("/api/match/pairings", json=payload, headers=headers)
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "bad_signature"


def test_stale_timestamp_is_401(api_client):
    stale = int(time.time()) - 301
    response = api_client.get("/api/match/pairings", headers=signed_headers(issued_at=stale))
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "stale_identity"


def test_timestamp_inside_the_tolerance_is_accepted(api_client):
    fresh_enough = int(time.time()) - 290
    response = api_client.get("/api/match/pairings", headers=signed_headers(issued_at=fresh_enough))
    assert response.status_code == 200


def test_unknown_role_is_401(api_client):
    headers = signed_headers()
    headers[HEADER_NAME] = sign_principal("visitor-01", "root", key=IDENTITY_KEY)
    response = api_client.get("/api/match/pairings", headers=headers)
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "unknown_role"


def test_plaintext_identity_header_is_403(api_client):
    """The old header style is refused even when a valid signature is present."""
    headers = signed_headers()
    headers["x-actor-roles"] = "ops_supervisor"
    response = api_client.get("/api/match/pairings", headers=headers)
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "legacy_identity_header"


def test_missing_signing_key_refuses_to_start(monkeypatch):
    monkeypatch.delenv("IDENTITY_SIGNING_KEY", raising=False)
    with pytest.raises(ConfigError):
        create_app()


def test_short_signing_key_refuses_to_start(monkeypatch):
    monkeypatch.setenv("IDENTITY_SIGNING_KEY", "short")
    with pytest.raises(ConfigError):
        create_app()


def test_missing_clock_tolerance_refuses_to_start(monkeypatch):
    """No default: an unset tolerance must stop the process, not widen the window."""
    monkeypatch.delenv("IDENTITY_CLOCK_TOLERANCE_SECONDS", raising=False)
    with pytest.raises(ConfigError):
        create_app()


def test_clock_tolerance_must_stay_between_one_and_300(monkeypatch):
    for rejected in ("0", "-1", "301", "abc"):
        monkeypatch.setenv("IDENTITY_CLOCK_TOLERANCE_SECONDS", rejected)
        with pytest.raises(ConfigError):
            create_app()
    for accepted in ("1", "300"):
        monkeypatch.setenv("IDENTITY_CLOCK_TOLERANCE_SECONDS", accepted)
        assert create_app() is not None


def test_key_removed_after_startup_yields_503(monkeypatch, api_client):
    """Runtime fail-closed: with the key gone, requests are refused, not trusted."""
    monkeypatch.delenv("IDENTITY_SIGNING_KEY", raising=False)
    response = api_client.get("/api/match/pairings", headers=signed_headers())
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "identity_not_configured"


def test_verify_rejects_a_malformed_value():
    with pytest.raises(IdentityError) as excinfo:
        verify_principal("only.three.parts", key=IDENTITY_KEY)
    assert excinfo.value.code == "malformed_identity"