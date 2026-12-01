"""create match_pairing

Revision ID: 0001_match_pairing
Revises:
Create Date: 2026-12-01
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_match_pairing"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "match_pairing",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("org_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("site_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("demand_type_code", sa.String(length=64), nullable=False),
        sa.Column("capability_code", sa.String(length=64), nullable=False),
        sa.Column("strength", sa.Numeric(precision=4, scale=3), nullable=False),
        sa.Column("algo_version", sa.Integer(), nullable=False),
        sa.CheckConstraint("algo_version >= 1", name="ck_match_pairing_algo_version_positive"),
        sa.CheckConstraint("strength > 0 AND strength <= 1", name="ck_match_pairing_strength_range"),
        sa.PrimaryKeyConstraint("id", name="pk_match_pairing"),
        sa.UniqueConstraint(
            "org_id",
            "site_id",
            "algo_version",
            "demand_type_code",
            "capability_code",
            name="uq_match_pairing_version_pair",
        ),
    )
    op.create_index(
        "ix_match_pairing_capability",
        "match_pairing",
        ["org_id", "site_id", "algo_version", "capability_code"],
        unique=False,
    )
    op.create_index(
        "ix_match_pairing_demand",
        "match_pairing",
        ["org_id", "site_id", "algo_version", "demand_type_code"],
        unique=False,
    )
    op.create_index(
        op.f("ix_match_pairing_org_id"), "match_pairing", ["org_id"], unique=False
    )
    op.create_index(
        op.f("ix_match_pairing_site_id"), "match_pairing", ["site_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_match_pairing_site_id"), table_name="match_pairing")
    op.drop_index(op.f("ix_match_pairing_org_id"), table_name="match_pairing")
    op.drop_index("ix_match_pairing_demand", table_name="match_pairing")
    op.drop_index("ix_match_pairing_capability", table_name="match_pairing")
    op.drop_table("match_pairing")
