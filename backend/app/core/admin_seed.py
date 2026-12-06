"""Idempotent initial admin user seeding helper (never resets existing passwords)."""
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password
from app.models.user import User


def ensure_admin_user(db: Session) -> User:
    """Seed the initial admin user if absent; never overwrite an existing admin's password."""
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

    if changed:
        db.commit()
        db.refresh(admin)
    return admin


def rotate_admin_password(db: Session, new_password: str) -> User:
    """Explicitly rotate the admin user's stored password hash."""
    cleaned = (new_password or "").strip()
    if len(cleaned) < 8:
        raise ValueError("New admin password must be at least 8 characters")
    admin = ensure_admin_user(db)
    admin.hashed_password = hash_password(cleaned)
    db.commit()
    db.refresh(admin)
    return admin
