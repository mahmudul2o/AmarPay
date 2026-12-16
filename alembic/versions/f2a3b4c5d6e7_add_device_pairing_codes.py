"""device pairing codes

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f2a3b4c5d6e7"
down_revision: str | None = "e1f2a3b4c5d6"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "device_pairing_codes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("device_id", sa.Integer(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_device_pairing_codes_device_id"),
        "device_pairing_codes",
        ["device_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_device_pairing_codes_code_hash"),
        "device_pairing_codes",
        ["code_hash"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_device_pairing_codes_code_hash"),
        table_name="device_pairing_codes",
    )
    op.drop_index(
        op.f("ix_device_pairing_codes_device_id"),
        table_name="device_pairing_codes",
    )
    op.drop_table("device_pairing_codes")
