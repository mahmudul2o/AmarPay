"""invoice redirect url and payment window

Revision ID: e1f2a3b4c5d6
Revises: c4e8a1b7d2f3
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e1f2a3b4c5d6"
down_revision: str | None = "c4e8a1b7d2f3"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "invoices", sa.Column("redirect_url", sa.String(length=500), nullable=True)
    )
    op.add_column(
        "invoices",
        sa.Column("payment_expires_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("invoices", "payment_expires_at")
    op.drop_column("invoices", "redirect_url")
