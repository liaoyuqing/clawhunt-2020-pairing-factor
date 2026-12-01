"""Only an operations supervisor holding match.pairing.config may edit."""
from __future__ import annotations

import pytest

from app.core.auth import (
    PERM_MATCH_PAIRING_CONFIG,
    PERM_MATCH_PAIRING_READ,
    ROLE_MEMBER,
    ROLE_OPS_SUPERVISOR,
    ROLE_PERMISSIONS,
    NotAuthenticated,
    PermissionDenied,
    Principal,
    require_permission,
)
from tests.support import MEMBER, ORG_ID, SITE_ID, member_principal, ops_principal


def test_role_map_grants_config_to_the_operations_supervisor_only():
    assert ROLE_PERMISSIONS[ROLE_OPS_SUPERVISOR] == frozenset(
        {PERM_MATCH_PAIRING_READ, PERM_MATCH_PAIRING_CONFIG}
    )
    assert ROLE_PERMISSIONS[ROLE_MEMBER] == frozenset({PERM_MATCH_PAIRING_READ})


def test_supervisor_holds_both_permissions():
    principal = ops_principal()
    assert principal.can(PERM_MATCH_PAIRING_CONFIG)
    assert principal.can(PERM_MATCH_PAIRING_READ)


def test_member_holds_read_but_not_config():
    principal = member_principal()
    assert principal.can(PERM_MATCH_PAIRING_READ)
    assert not principal.can(PERM_MATCH_PAIRING_CONFIG)


def test_require_permission_returns_the_principal_when_allowed():
    principal = ops_principal()
    assert require_permission(principal, PERM_MATCH_PAIRING_CONFIG) is principal


def test_require_permission_refuses_a_member():
    with pytest.raises(PermissionDenied) as excinfo:
        require_permission(member_principal(), PERM_MATCH_PAIRING_CONFIG)
    assert excinfo.value.permission == PERM_MATCH_PAIRING_CONFIG
    assert excinfo.value.actor_id == MEMBER
    assert excinfo.value.status_code == 403


def test_require_permission_refuses_an_anonymous_caller():
    with pytest.raises(NotAuthenticated):
        require_permission(None, PERM_MATCH_PAIRING_READ)


def test_explicit_grant_lifts_a_member_to_config():
    principal = Principal.build(
        actor_id=MEMBER,
        org_id=ORG_ID,
        site_id=SITE_ID,
        roles=[ROLE_MEMBER],
        permissions=[PERM_MATCH_PAIRING_CONFIG],
    )
    assert principal.can(PERM_MATCH_PAIRING_CONFIG)


def test_unknown_role_grants_nothing():
    principal = Principal.build(
        actor_id="visitor-01",
        org_id=ORG_ID,
        site_id=SITE_ID,
        roles=["visitor"],
    )
    assert principal.permissions == frozenset()
