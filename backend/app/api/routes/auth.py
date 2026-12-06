from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_current_user
from app.core.admin_seed import ensure_admin_user
from app.core.config import settings
from app.schemas.auth import AuthenticatedUser, RegisterRequest, LoginRequest, TokenResponse
from app.models.user import User
from app.core.security import hash_password, verify_password, create_access_token

router = APIRouter(prefix="/auth", tags=["auth"])


def _build_token_response(user: User) -> TokenResponse:
    token = create_access_token({
        "sub": str(user.id),
        "role": user.role,
        "is_admin": user.is_admin,
    })
    return TokenResponse(
        access_token=token,
        user=AuthenticatedUser(
            id=str(user.id),
            name=user.name,
            email=user.email,
            role=user.role,
            is_admin=user.is_admin,
        ),
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    normalized_email = payload.email.strip().lower()
    if normalized_email == settings.ADMIN_EMAIL.strip().lower():
        raise HTTPException(status_code=400, detail="Email already registered")

    existing = db.query(User).filter(func.lower(User.email) == normalized_email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

    user = User(
        name=payload.name.strip(),
        email=normalized_email,
        hashed_password=hash_password(payload.password),
        role="user",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return _build_token_response(user)


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    normalized_email = payload.email.strip().lower()
    user = db.query(User).filter(func.lower(User.email) == normalized_email).first()
    if user is None and normalized_email == settings.ADMIN_EMAIL.strip().lower():
        # Seed initial admin only if absent; never reset an existing admin's password.
        user = ensure_admin_user(db)
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not user.is_active:
        raise HTTPException(status_code=401, detail="User account is inactive")

    return _build_token_response(user)


@router.get("/me", response_model=AuthenticatedUser)
def get_me(current_user: User = Depends(get_current_user)):
    return AuthenticatedUser(
        id=str(current_user.id),
        name=current_user.name,
        email=current_user.email,
        role=current_user.role,
        is_admin=current_user.is_admin,
    )
