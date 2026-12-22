"""Alembic entry point. The database comes from DATABASE_URL, never from alembic.ini."""
import re

from alembic import context
from sqlalchemy import create_engine, pool

from app.config import Settings

url = context.get_x_argument(as_dictionary=True).get("url") or Settings().database_url
engine = create_engine(re.sub(r"^postgres(ql)?://", "postgresql+psycopg://", url), poolclass=pool.NullPool)

with engine.connect() as connection:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()
