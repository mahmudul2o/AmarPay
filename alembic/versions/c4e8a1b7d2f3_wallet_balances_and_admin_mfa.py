"""wallet balances and admin mfa

Revision ID: c4e8a1b7d2f3
Revises: b7d1e4f6a2c9
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c4e8a1b7d2f3"
down_revision: str | None = "b7d1e4f6a2c9"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "payment_accounts", sa.Column("last_balance_poisha", sa.BigInteger(), nullable=True)
    )
    op.add_column(
        "payment_accounts",
        sa.Column("last_balance_at", sa.DateTime(timezone=True), nullable=True),
    )
    with op.batch_alter_table("sms_events") as batch_op:
        batch_op.add_column(sa.Column("balance_poisha", sa.BigInteger(), nullable=True))
        batch_op.add_column(
            sa.Column("balance_before_poisha", sa.BigInteger(), nullable=True)
        )
        batch_op.add_column(sa.Column("matched_invoice_id", sa.Integer(), nullable=True))
        batch_op.create_index(
            op.f("ix_sms_events_matched_invoice_id"),
            ["matched_invoice_id"],
            unique=False,
        )
        batch_op.create_foreign_key(
            "fk_sms_events_matched_invoice_id_invoices",
            "invoices",
            ["matched_invoice_id"],
            ["id"],
        )
    op.add_column("admin_users", sa.Column("totp_secret", sa.String(length=64), nullable=True))
    op.add_column(
        "admin_users",
        sa.Column("totp_confirmed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "admin_sessions",
        sa.Column("mfa_verified", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "admin_recovery_codes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("admin_user_id", sa.Integer(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["admin_user_id"], ["admin_users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_admin_recovery_codes_admin_user_id"),
        "admin_recovery_codes",
        ["admin_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_admin_recovery_codes_code_hash"),
        "admin_recovery_codes",
        ["code_hash"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_admin_recovery_codes_code_hash"), table_name="admin_recovery_codes")
    op.drop_index(
        op.f("ix_admin_recovery_codes_admin_user_id"), table_name="admin_recovery_codes"
    )
    op.drop_table("admin_recovery_codes")
    op.drop_column("admin_sessions", "mfa_verified")
    op.drop_column("admin_users", "totp_confirmed_at")
    op.drop_column("admin_users", "totp_secret")
    with op.batch_alter_table("sms_events") as batch_op:
        batch_op.drop_constraint(
            "fk_sms_events_matched_invoice_id_invoices", type_="foreignkey"
        )
        batch_op.drop_index(op.f("ix_sms_events_matched_invoice_id"))
        batch_op.drop_column("matched_invoice_id")
        batch_op.drop_column("balance_before_poisha")
        batch_op.drop_column("balance_poisha")
    op.drop_column("payment_accounts", "last_balance_at")
    op.drop_column("payment_accounts", "last_balance_poisha")
