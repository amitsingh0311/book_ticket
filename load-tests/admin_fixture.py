"""Seed accounts in the disposable adminlab container only."""
from app.factory import create_app
from app.auth.routes import hash_password
from app.extensions import db
from app.models import User
import os

if os.environ.get("ADMINLAB_FIXTURE") != "yes":
    raise SystemExit("Disposable environment only")
with create_app().app_context():
    if db.session.scalar(db.select(User.id).where(User.email != "migration@example.invalid")):
        raise SystemExit("Expected empty lab")
    for name in ["root","staff","buyer"]:
        db.session.add(User(full_name=name,email=name+"@example.com",
            role="SUPER_ADMIN" if name=="root" else "CUSTOMER",
            password_hash=hash_password(os.environ["ADMINLAB_PASSWORD"])))
    db.session.commit()
