"""Alembic env — reads KB_DATABASE_URL from env only."""
from __future__ import annotations

import os

from alembic import context
from sqlalchemy import create_engine

from src.models import Base

config = context.config
url = os.environ.get("KB_DATABASE_URL")
if not url:
    raise RuntimeError("KB_DATABASE_URL must be set for migrations (env-only config)")
config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))


def run_migrations_online() -> None:
    engine = create_engine(url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
