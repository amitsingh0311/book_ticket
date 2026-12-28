"""One durable full refund per payment. Legacy obligations remain unscheduled."""
from alembic import op
import sqlalchemy as sa

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("payments", sa.Column("provider_refund_id", sa.String(100)))
    op.add_column("payments", sa.Column("refund_reason", sa.String(70)))
    op.add_column("payments", sa.Column("refund_attempts", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("payments", sa.Column("refund_due_at", sa.DateTime(timezone=True)))
    op.create_index("ix_payments_refund_due_at", "payments", ["refund_due_at"])
    op.create_unique_constraint("uq_payments_provider_refund", "payments", ["provider_refund_id"])


def downgrade():
    op.drop_constraint("uq_payments_provider_refund", "payments", type_="unique")
    op.drop_index("ix_payments_refund_due_at", table_name="payments")
    for name in ("refund_due_at", "refund_attempts", "refund_reason", "provider_refund_id"):
        op.drop_column("payments", name)
