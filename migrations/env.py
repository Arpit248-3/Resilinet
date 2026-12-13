from alembic import context

from backend.config import Settings
from backend.persistence.db import database
from backend.persistence.v1 import metadata

settings = context.config.attributes.get("settings") or Settings()
engine = database(settings, create=True)
with engine.connect() as connection:
    connection.exec_driver_sql("BEGIN IMMEDIATE")
    context.configure(connection=connection, target_metadata=metadata, transactional_ddl=True)
    with context.begin_transaction():
        context.run_migrations()
    connection.commit()
