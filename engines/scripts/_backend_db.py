"""Connect engine seeders to the repository backend's Neon database session."""

import os
import sys
from pathlib import Path
from urllib.parse import urlparse


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPOSITORY_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _read_database_url(env_path: Path) -> str | None:
    if not env_path.is_file():
        return None
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, separator, value = line.partition("=")
        if not separator or key.strip() != "DATABASE_URL":
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        return value or None
    return None


def configure_backend_db(db_url: str | None = None):
    """Load a Neon URL, then use the backend's configured SQLAlchemy session."""
    database_url = (
        db_url
        or _read_database_url(BACKEND_ROOT / ".env")
        or os.environ.get("DATABASE_URL")
    )
    if not database_url:
        raise RuntimeError(
            "DATABASE_URL was not provided and backend/.env has no DATABASE_URL"
        )
    if database_url.startswith("postgres://"):
        database_url = "postgresql://" + database_url[len("postgres://"):]
    parsed = urlparse(database_url)
    if parsed.scheme not in {"postgresql", "postgresql+psycopg2"}:
        raise ValueError("Seeder DATABASE_URL must use PostgreSQL")
    if not parsed.hostname or not parsed.hostname.endswith(".neon.tech"):
        raise ValueError("Seeder DATABASE_URL must target a Neon PostgreSQL host")

    os.environ["DATABASE_URL"] = database_url
    from app.db.session import SessionLocal, engine

    return SessionLocal, engine
