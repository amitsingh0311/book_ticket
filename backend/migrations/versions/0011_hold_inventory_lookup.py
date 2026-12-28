"""Index inventory lookups during hold contention and expiry."""
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_hold_items_show_seat_id", "hold_items", ["show_seat_id"])


def downgrade():
    op.drop_index("ix_hold_items_show_seat_id", table_name="hold_items")
