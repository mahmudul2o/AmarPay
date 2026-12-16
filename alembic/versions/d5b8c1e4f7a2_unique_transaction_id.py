"""unique transaction ID across submissions

Revision ID: d5b8c1e4f7a2
Revises: fcab47202a30
Create Date: 2026-12-16
"""

from collections.abc import Sequence

from alembic import op

revision: str = "d5b8c1e4f7a2"
down_revision: str | None = "fcab47202a30"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("payment_submissions") as batch_op:
        batch_op.drop_constraint("uq_submission_account_trx", type_="unique")
        batch_op.drop_index("ix_payment_submissions_transaction_id")
        batch_op.create_unique_constraint("uq_submission_trx", ["transaction_id"])


def downgrade() -> None:
    with op.batch_alter_table("payment_submissions") as batch_op:
        batch_op.drop_constraint("uq_submission_trx", type_="unique")
        batch_op.create_index(
            "ix_payment_submissions_transaction_id", ["transaction_id"], unique=False
        )
        batch_op.create_unique_constraint(
            "uq_submission_account_trx", ["payment_account_id", "transaction_id"]
        )
