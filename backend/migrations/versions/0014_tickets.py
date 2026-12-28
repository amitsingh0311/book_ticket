"""Issue one opaque admission credential per confirmed seat."""
import secrets
import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"


def upgrade():
    op.add_column("booking_items", sa.Column("ticket_code", sa.String(32)))
    op.add_column("booking_items", sa.Column("admitted_at", sa.DateTime(timezone=True)))
    op.add_column("booking_items", sa.Column("admitted_by", sa.Integer()))
    op.create_foreign_key("fk_admitted_by", "booking_items", "users", ["admitted_by"], ["id"])
    op.create_index("uq_ticket_code", "booking_items", ["ticket_code"], unique=True)
    conn = op.get_bind()
    rows = conn.execute(sa.text("""
        SELECT i.id FROM booking_items i JOIN bookings b ON i.booking_id=b.id
        JOIN shows s ON s.id=b.show_id WHERE b.status='CONFIRMED' AND i.is_active
        AND s.ends_at > CURRENT_TIMESTAMP
    """))
    for batch in rows.partitions(500):
        conn.execute(sa.text("UPDATE booking_items SET ticket_code=:code WHERE id=:id"),
                     [{"id": row.id, "code": secrets.token_hex(16)} for row in batch])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT 1 FROM booking_items WHERE admitted_at IS NOT NULL)")):
        raise RuntimeError("Cannot discard admission history. Roll back the application without dropping ticket columns.")
    op.drop_index("uq_ticket_code", table_name="booking_items")
    op.drop_constraint("fk_admitted_by", "booking_items", type_="foreignkey")
    for name in ("ticket_code", "admitted_at", "admitted_by"):
        op.drop_column("booking_items", name)
