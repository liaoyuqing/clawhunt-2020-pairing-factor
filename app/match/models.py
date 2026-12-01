"""ORM model for ``match_pairing``.

One row is one (demand type, capability) pair inside one algorithm version.
Rows are never updated in place: a revision copies the current version into a
new ``algo_version`` and applies the change there, so every published version
stays byte-for-byte readable.
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import CheckConstraint, Index, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.fields import UnifiedBusinessColumns

DEMAND_TYPE_CODE_MAX = 64
CAPABILITY_CODE_MAX = 64


class MatchPairing(UnifiedBusinessColumns, Base):
    """Demand type <-> capability pairing with a 0-1 strength."""

    __tablename__ = "match_pairing"
    __table_args__ = (
        UniqueConstraint(
            "org_id",
            "site_id",
            "algo_version",
            "demand_type_code",
            "capability_code",
            name="uq_match_pairing_version_pair",
        ),
        CheckConstraint("strength > 0 AND strength <= 1", name="strength_range"),
        CheckConstraint("algo_version >= 1", name="algo_version_positive"),
        Index("ix_match_pairing_demand", "org_id", "site_id", "algo_version", "demand_type_code"),
        Index("ix_match_pairing_capability", "org_id", "site_id", "algo_version", "capability_code"),
    )

    demand_type_code: Mapped[str] = mapped_column(String(DEMAND_TYPE_CODE_MAX), nullable=False)
    capability_code: Mapped[str] = mapped_column(String(CAPABILITY_CODE_MAX), nullable=False)
    strength: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    algo_version: Mapped[int] = mapped_column(Integer, nullable=False)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"MatchPairing(v={self.algo_version}, "
            f"{self.demand_type_code}->{self.capability_code}, {self.strength})"
        )
