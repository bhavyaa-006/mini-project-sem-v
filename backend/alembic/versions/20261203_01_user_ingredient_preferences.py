"""Add user ingredient preferences."""
from alembic import op
from sqlalchemy import Column, JSON, inspect

revision = "20261203_01"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if not inspector.has_table("users"):
        return
    columns = {column["name"] for column in inspector.get_columns("users")}
    if "ingredient_preferences" not in columns:
        op.add_column(
            "users",
            Column("ingredient_preferences", JSON(), nullable=False, server_default="[]"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if inspector.has_table("users"):
        columns = {column["name"] for column in inspector.get_columns("users")}
        if "ingredient_preferences" in columns:
            op.drop_column("users", "ingredient_preferences")
