"""Idempotent admin user seeding helper."""
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password, verify_password
from app.models.user import User


def ensure_admin_user(db: Session) -> User:
    """Ensure the configured admin account exists with role='admin' and active status."""
    admin_email = settings.ADMIN_EMAIL.strip().lower()
    admin_password = settings.ADMIN_PASSWORD

    admin = db.query(User).filter(func.lower(User.email) == admin_email).first()
    if not admin:
        admin = User(
            name="SafeScan Admin",
            email=admin_email,
            hashed_password=hash_password(admin_password),
            role="admin",
            is_active=True,
        )
        db.add(admin)
        db.commit()
        db.refresh(admin)
        return admin

    changed = False
    if admin.role != "admin":
        admin.role = "admin"
        changed = True
    if not admin.is_active:
        admin.is_active = True
        changed = True
    if not verify_password(admin_password, admin.hashed_password):
        admin.hashed_password = hash_password(admin_password)
        changed = True

    if changed:
        db.commit()
        db.refresh(admin)
    return admin
