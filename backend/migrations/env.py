from alembic import context
from sqlalchemy import create_engine

from app.config import Settings
from app.db.models.enterprise import metadata

url = Settings().database_url
if context.is_offline_mode():
    context.configure(target_metadata=metadata, url=url, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with create_engine(url).connect() as connection:
        context.configure(target_metadata=metadata, connection=connection)
        with context.begin_transaction():
            context.run_migrations()
