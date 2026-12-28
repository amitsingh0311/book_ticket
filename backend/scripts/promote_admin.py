"""Promote an existing local account to SUPER_ADMIN for development."""

import sys

from app.extensions import db
from app.factory import create_app
from app.models.auth import User


if len(sys.argv) != 2:
    raise SystemExit("Usage: python scripts/promote_admin.py email@example.com")

app = create_app()
with app.app_context():
    email = sys.argv[1].strip().lower()
    user = db.session.scalar(db.select(User).where(User.email == email))
    if not user:
        raise SystemExit(f"No account found for {email}. Register it first.")
    if user.status != "ACTIVE" or not user.password_hash:
        raise SystemExit("Verify the account first.")
    from app.models.catalogue import Assignment, Audit
    db.session.add(Audit(actor_id=user.id, action="operator.bootstrap", entity_id=user.id,
                         changes={"before":user.role,"after":"SUPER_ADMIN"}))
    db.session.execute(db.delete(Assignment).where(Assignment.user_id == user.id))
    user.role = "SUPER_ADMIN"
    db.session.commit()
    print(f"Promoted {email} to SUPER_ADMIN. Sign in again to receive the role in the UI.")
