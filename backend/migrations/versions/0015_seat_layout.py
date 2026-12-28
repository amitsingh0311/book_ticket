"""Snapshot seat properties at publication, retaining existing show prices."""
from alembic import op
import sqlalchemy as sa

revision = "0015"
down_revision = "0014"


def upgrade():
    for table in ("seats", "show_seats"):
        for name in ("accessible", "aisle_after"):
            op.add_column(table, sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("show_seats", sa.Column("category", sa.String(30), nullable=False, server_default="STANDARD"))
    op.execute("UPDATE show_seats SET category = seats.category FROM seats "
               "WHERE seats.id = show_seats.seat_id AND seats.category <> 'STANDARD'")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT 1 FROM show_seats WHERE status='BLOCKED' "
                                   "OR accessible OR aisle_after OR category <> 'STANDARD') "
                                   "OR EXISTS(SELECT 1 FROM seats WHERE accessible OR aisle_after)")):
        raise RuntimeError("Keep the layout columns while custom inventory exists.")
    op.drop_column("show_seats", "category")
    for table in ("seats", "show_seats"):
        for name in ("accessible", "aisle_after"):
            op.drop_column(table, name)
