"""Durable capture reconciliation and provider-mode separation."""
from alembic import op
import sqlalchemy as sa

revision = "0016"
down_revision = "0015"


def upgrade():
    op.add_column("payments", sa.Column("gateway_mode", sa.String(12)))
    op.add_column("payments", sa.Column("check_due_at", sa.DateTime(timezone=True)))
    op.add_column("payments", sa.Column("checked_at", sa.DateTime(timezone=True)))
    op.add_column("payments", sa.Column("check_issue", sa.String(80)))
    op.create_index("ix_payments_check_due_at", "payments", ["check_due_at"])
    op.execute("UPDATE payments SET check_due_at=CURRENT_TIMESTAMP WHERE provider='RAZORPAY' "
               "AND status IN ('INITIATED','FAILED') AND provider_order_id IS NOT NULL")


def downgrade():
    op.drop_index("ix_payments_check_due_at", table_name="payments")
    for name in ("gateway_mode", "check_due_at", "checked_at", "check_issue"):
        op.drop_column("payments", name)
