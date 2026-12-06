from logging.config import fileConfig
import os
import sys

from sqlalchemy import engine_from_config, pool
from alembic import context

config = context.config
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Import Base and models so Alembic detects all tables
from app.db.base import Base  # noqa: E402
from app.models.user import User  # noqa: F401, E402
from app.models.product import Product  # noqa: F401, E402
from app.models.ingredient import Ingredient  # noqa: F401, E402
from app.models.hazard_ingredient import HazardIngredient  # noqa: F401, E402
from app.models.scan import Scan  # noqa: F401, E402
from app.models.result import Result  # noqa: F401, E402

target_metadata = Base.metadata

# Override sqlalchemy.url with explicit attribute / DATABASE_URL env / settings.DATABASE_URL
from app.core.config import settings
_db_url = config.attributes.get("sqlalchemy_url") or os.getenv("DATABASE_URL") or settings.DATABASE_URL
config.set_main_option("sqlalchemy.url", str(_db_url).replace("%", "%%"))


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
