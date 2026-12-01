"""Permission gate for the pairing table.

Roles imply permissions; an operator can also be granted a permission
directly (``X-Actor-Permissions``).  Both the HTTP layer and the service
layer call :func:`require_permission`, so a direct service call from a script
cannot bypass the rule that only an operations supervisor may edit the table.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Iterable

PERM_MATCH_PAIRING_READ = "match.pairing.read"
PERM_MATCH_PAIRING_CONFIG = "match.pairing.config"

ROLE_OPS_SUPERVISOR = "ops_supervisor"
ROLE_MEMBER = "member"

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    ROLE_OPS_SUPERVISOR: frozenset({PERM_MATCH_PAIRING_READ, PERM_MATCH_PAIRING_CONFIG}),
    ROLE_MEMBER: frozenset({PERM_MATCH_PAIRING_READ}),
}


class AuthError(Exception):
    """Base class for the two refusal modes handled by the API layer."""

    status_code = 400
    code = "auth_error"


class NotAuthenticated(AuthError):
    status_code = 401
    code = "not_authenticated"


class PermissionDenied(AuthError):
    status_code = 403
    code = "permission_denied"

    def __init__(self, permission: str, actor_id: str) -> None:
        super().__init__(f"actor {actor_id} lacks permission {permission}")
        self.permission = permission
        self.actor_id = actor_id


@dataclass(frozen=True)
class Principal:
    """The authenticated caller together with the tenant it acts for."""

    actor_id: str
    org_id: uuid.UUID
    site_id: uuid.UUID
    roles: frozenset[str] = field(default_factory=frozenset)
    permissions: frozenset[str] = field(default_factory=frozenset)

    @classmethod
    def build(
        cls,
        *,
        actor_id: str,
        org_id: uuid.UUID,
        site_id: uuid.UUID,
        roles: Iterable[str] = (),
        permissions: Iterable[str] = (),
    ) -> "Principal":
        implied: set[str] = set()
        for role in roles:
            implied |= ROLE_PERMISSIONS.get(role, frozenset())
        return cls(
            actor_id=actor_id,
            org_id=org_id,
            site_id=site_id,
            roles=frozenset(roles),
            permissions=frozenset(implied | set(permissions)),
        )

    def can(self, permission: str) -> bool:
        return permission in self.permissions


def require_permission(principal: Principal | None, permission: str) -> Principal:
    """Return the principal when allowed, otherwise raise the matching error."""
    if principal is None:
        raise NotAuthenticated("no authenticated principal")
    if not principal.can(permission):
        raise PermissionDenied(permission, principal.actor_id)
    return principal
