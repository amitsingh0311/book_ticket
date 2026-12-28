"""Customer saved events, inbox settings and opt-in offer discovery."""
from alembic import op
import sqlalchemy as sa

revision = "0019"
down_revision = "0018"


def upgrade():
    op.add_column("promotions", sa.Column("discoverable", sa.Boolean, nullable=False, server_default=sa.false()))
    op.create_table("saved_events",
                    sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), primary_key=True),
                    sa.Column("event_id", sa.Integer, sa.ForeignKey("events.id"), primary_key=True),
                    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("inbox_settings",
                    sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), primary_key=True),
                    sa.Column("preferences", sa.JSON, nullable=False),
                    sa.Column("seen", sa.JSON, nullable=False))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT FROM saved_events) OR "
                                    "EXISTS(SELECT FROM inbox_settings) OR "
                                    "EXISTS(SELECT FROM promotions WHERE discoverable)")):
        raise RuntimeError("Preserve customer settings and offer visibility before downgrade.")
    op.drop_table("inbox_settings")
    op.drop_table("saved_events")
    op.drop_column("promotions", "discoverable")
