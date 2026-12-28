"""Venue promotions and immutable booking discounts."""
import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"


def upgrade():
    op.create_table("promotions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("venue_id", sa.Integer, sa.ForeignKey("venues.id"), nullable=False, index=True),
        sa.Column("event_id", sa.Integer, sa.ForeignKey("events.id")),
        sa.Column("code", sa.String(24), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("value", sa.Numeric(10, 2), nullable=False),
        sa.Column("minimum", sa.Numeric(10, 2), nullable=False),
        sa.Column("first_only", sa.Boolean, nullable=False),
        sa.Column("max_uses", sa.Integer, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active", sa.Boolean, nullable=False),
        sa.UniqueConstraint("venue_id", "code", name="uq_venue_code"))
    op.add_column("bookings", sa.Column("promotion_id", sa.Integer, sa.ForeignKey("promotions.id"), index=True))
    op.add_column("bookings", sa.Column("discount", sa.Numeric(10, 2), nullable=False, server_default="0"))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT 1 FROM promotions)")):
        raise RuntimeError("Preserve promotion history before downgrade.")
    op.drop_column("bookings", "discount")
    op.drop_column("bookings", "promotion_id")
    op.drop_table("promotions")
