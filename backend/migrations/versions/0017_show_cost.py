"""Optional show costs for venue performance reports."""
import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"


def upgrade():
    op.add_column("shows", sa.Column("reported_cost", sa.Numeric(14, 2)))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT 1 FROM shows WHERE reported_cost IS NOT NULL)")):
        raise RuntimeError("Export and clear reported show costs before removing this column.")
    op.drop_column("shows", "reported_cost")
