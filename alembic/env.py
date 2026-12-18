import os
import re
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from minime.config import load_config
from minime.db.models import Base
from minime.db.session import validate_postgres_url

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_database_url() -> str:
    test_url_env = context.get_x_argument(as_dictionary=True).get("test_database_url_env")
    if test_url_env is not None:
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*_TEST_DATABASE_URL", test_url_env):
            raise ValueError("Alembic test database reference must end in _TEST_DATABASE_URL.")
        db_url = os.environ.get(test_url_env)
        if not db_url:
            raise ValueError(f"Alembic test database environment variable {test_url_env} is unavailable.")
    else:
        app_config = load_config()
        db_url = app_config.database.resolve_url()
    validate_postgres_url(db_url)
    if db_url.startswith("postgresql://"):
        db_url = db_url.replace("postgresql://", "postgresql+psycopg://", 1)
    return db_url


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = get_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    url = get_database_url()
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = url

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
        )

        with context.begin_transaction():
            context.run_migrations()
        connection.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
