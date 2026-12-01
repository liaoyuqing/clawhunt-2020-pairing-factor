"""Signed caller identity for the HTTP surface (fail-closed).

The service never trusts plaintext identity headers.  The gateway signs
``agent_id|role|ts`` with a shared secret and forwards it as::

    X-Principal: <agent_id>.<role>.<ts>.<hex hmac-sha256>

A missing, malformed, stale or badly signed header is refused with 401, and the
old plaintext headers (``X-Actor-Id``, ``X-Actor-Roles``, ``X-Role`` ...) are
refused with 403.  A gateway that is misconfigured or bypassed therefore degrades
closed instead of turning into an impersonation path.  The signing key is read
from the environment only; without it :func:`signing_key` raises
:class:`ConfigError` and the application refuses to start.  The clock tolerance
is equally required and bounded (see :func:`clock_tolerance`); neither setting
has a built-in default.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time
from collections.abc import Iterable
from dataclasses import dataclass

SIGNING_KEY_ENV = "IDENTITY_SIGNING_KEY"
TOLERANCE_ENV = "IDENTITY_CLOCK_TOLERANCE_SECONDS"
MIN_KEY_LENGTH = 16
MIN_TOLERANCE_SECONDS = 1
MAX_TOLERANCE_SECONDS = 300

HEADER_NAME = "X-Principal"
LEGACY_HEADERS: frozenset[str] = frozenset(
    {"x-actor-id", "x-actor-roles", "x-actor-permissions", "x-role"}
)
ROLE_WHITELIST: frozenset[str] = frozenset({"ops_supervisor", "member"})

PART_SEPARATOR = "."
MESSAGE_SEPARATOR = "|"


class ConfigError(RuntimeError):
    """The service cannot run safely: the signing key is absent or unusable."""


class IdentityError(Exception):
    """A refusal that maps directly onto an HTTP status code."""

    def __init__(self, code: str, message: str, status_code: int = 401) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class Identity:
    """The verified caller: who, which role, and when the gateway signed it."""

    agent_id: str
    role: str
    issued_at: int


def signing_key() -> str:
    """Return the configured secret, or raise before any request is served."""
    key = os.environ.get(SIGNING_KEY_ENV, "").strip()
    if not key:
        raise ConfigError(f"{SIGNING_KEY_ENV} is not set; refusing to start")
    if len(key) < MIN_KEY_LENGTH:
        raise ConfigError(f"{SIGNING_KEY_ENV} must be at least {MIN_KEY_LENGTH} characters")
    return key


def clock_tolerance() -> int:
    """Allowed clock skew in seconds.

    Required, no default: an unset or out-of-range value refuses to start rather
    than silently widening the replay window.  The upper bound is the assumed
    worst-case drift between the gateway clock and this service; anything larger
    has to be argued for explicitly, not inherited.
    """
    raw = os.environ.get(TOLERANCE_ENV, "").strip()
    if not raw:
        raise ConfigError(f"{TOLERANCE_ENV} is not set; refusing to start")
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{TOLERANCE_ENV} must be an integer number of seconds") from exc
    if not MIN_TOLERANCE_SECONDS <= value <= MAX_TOLERANCE_SECONDS:
        raise ConfigError(
            f"{TOLERANCE_ENV} must be between {MIN_TOLERANCE_SECONDS} and "
            f"{MAX_TOLERANCE_SECONDS} seconds"
        )
    return value


def signature(agent_id: str, role: str, issued_at: int, key: str) -> str:
    """HMAC-SHA256 over ``agent_id|role|ts``, hex encoded."""
    message = MESSAGE_SEPARATOR.join((agent_id, role, str(issued_at))).encode("utf-8")
    return hmac.new(key.encode("utf-8"), message, hashlib.sha256).hexdigest()


def sign_principal(
    agent_id: str,
    role: str,
    *,
    key: str | None = None,
    issued_at: int | None = None,
) -> str:
    """Build the header value (used by the tools, the tests and the gateway)."""
    secret = key or signing_key()
    moment = int(time.time()) if issued_at is None else int(issued_at)
    return PART_SEPARATOR.join(
        (agent_id, role, str(moment), signature(agent_id, role, moment, secret))
    )


def reject_legacy_headers(header_names: Iterable[str]) -> None:
    """Plaintext identity headers are an error, not a fallback."""
    for name in header_names:
        if name.lower() in LEGACY_HEADERS:
            raise IdentityError(
                "legacy_identity_header",
                f"plaintext identity header {name} is not accepted",
                status_code=403,
            )


def verify_principal(
    value: str | None,
    *,
    key: str | None = None,
    now: int | None = None,
) -> Identity:
    """Validate the signed header and return the caller, or raise IdentityError."""
    secret = key or signing_key()
    if not value:
        raise IdentityError("not_authenticated", f"missing header {HEADER_NAME}")
    parts = value.split(PART_SEPARATOR)
    if len(parts) != 4:
        raise IdentityError("malformed_identity", "expected agent_id.role.ts.sig")
    agent_id, role, raw_issued_at, provided = parts
    if not agent_id or len(agent_id) > 128:
        raise IdentityError("malformed_identity", "agent_id must be 1-128 characters")
    if role not in ROLE_WHITELIST:
        raise IdentityError("unknown_role", f"role {role!r} is not in the whitelist")
    try:
        issued_at = int(raw_issued_at)
    except ValueError as exc:
        raise IdentityError("malformed_identity", "timestamp must be unix seconds") from exc
    current = int(time.time()) if now is None else int(now)
    if abs(current - issued_at) > clock_tolerance():
        raise IdentityError("stale_identity", "signature timestamp outside the tolerance")
    expected = signature(agent_id, role, issued_at, secret)
    if not hmac.compare_digest(expected, provided):
        raise IdentityError("bad_signature", "signature mismatch")
    return Identity(agent_id=agent_id, role=role, issued_at=issued_at)


__all__ = [
    "ConfigError",
    "HEADER_NAME",
    "Identity",
    "IdentityError",
    "LEGACY_HEADERS",
    "MAX_TOLERANCE_SECONDS",
    "MIN_TOLERANCE_SECONDS",
    "ROLE_WHITELIST",
    "SIGNING_KEY_ENV",
    "TOLERANCE_ENV",
    "clock_tolerance",
    "reject_legacy_headers",
    "sign_principal",
    "signature",
    "signing_key",
    "verify_principal",
]