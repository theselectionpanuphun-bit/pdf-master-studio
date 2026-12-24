from alembic import context

from database.models import Base
from database.session import get_engine

with get_engine().connect() as conn:
    context.configure(connection=conn, target_metadata=Base.metadata, render_as_batch=conn.dialect.name == "sqlite")
    with context.begin_transaction():
        context.run_migrations()
