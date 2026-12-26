from app.core.config import settings
from app.repositories.postgres_repository import PostgresRepository, open_postgres_connection
from langgraph.checkpoint.postgres import PostgresSaver


def main() -> None:
    settings.validate_postgres_migration_configuration()
    with open_postgres_connection(autocommit=True, migration=True) as connection:
        PostgresRepository().initialize(connection)
        PostgresSaver(connection).setup()


if __name__ == "__main__":
    main()
