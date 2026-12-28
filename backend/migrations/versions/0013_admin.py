"""Scoped venue administration."""

from alembic import op
import sqlalchemy as sa

revision = "0013"
down_revision = "0012"


def upgrade():
    op.add_column(
        "events", sa.Column("venue_id", sa.Integer, sa.ForeignKey("venues.id"))
    )
    op.add_column("events", sa.Column("poster_url", sa.String(2048)))
    op.create_index("ix_events_venue_id", "events", ["venue_id"])
    op.create_table(
        "admin_venue_assignments",
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), primary_key=True),
        sa.Column(
            "venue_id",
            sa.Integer,
            sa.ForeignKey("venues.id"),
            primary_key=True,
            index=True,
        ),
    )
    op.create_table(
        "admin_audit_logs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("actor_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("venue_id", sa.Integer, sa.ForeignKey("venues.id"), index=True),
        sa.Column("action", sa.String(80), nullable=False),
        sa.Column("entity_id", sa.Integer, nullable=False),
        sa.Column("changes", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.execute("UPDATE users SET role='SUPER_ADMIN' WHERE role='ADMIN'")


def downgrade():
    op.execute("UPDATE users SET role='CUSTOMER' WHERE role='VENUE_ADMIN'")
    op.execute("UPDATE users SET role='ADMIN' WHERE role='SUPER_ADMIN'")
    op.drop_table("admin_audit_logs")
    op.drop_table("admin_venue_assignments")
    op.drop_column("events", "poster_url")
    op.drop_column("events", "venue_id")
