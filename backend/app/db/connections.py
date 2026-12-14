from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from neo4j import GraphDatabase
from sqlalchemy import create_engine, text

from app.config import Settings


class Connections:
    def __init__(self, settings: Settings):
        timeout = settings.request_timeout
        self.sql = create_engine(
            settings.database_url,
            pool_timeout=timeout,
            connect_args={
                "connect_timeout": timeout,
                "options": f"-c statement_timeout={timeout * 1000}",
            },
        )
        self.analytics_sql = None
        analytics_url = settings.analytics_database_url
        if analytics_url is not None:
            self.analytics_sql = create_engine(
                analytics_url,
                pool_size=2,
                max_overflow=0,
                pool_timeout=3,
                connect_args={
                    "connect_timeout": min(timeout, 3),
                    "options": "-c search_path=pg_catalog,analytics -c statement_timeout=3000",
                },
            )
        self.graph = GraphDatabase.driver(
            f"bolt://{settings.neo4j_host}:{settings.neo4j_port}",
            auth=("neo4j", settings.neo4j_password.get_secret_value()),
            connection_timeout=timeout,
            connection_acquisition_timeout=timeout,
        )

    def postgres(self) -> None:
        with self.sql.connect() as connection:
            connection.execute(text("SELECT 1")).scalar_one()

    def readiness(self) -> dict[str, bool]:
        def available(probe: Callable[[], None]) -> bool:
            try:
                probe()
                return True
            except Exception:
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            checks = {
                "postgres": pool.submit(available, self.postgres),
                "neo4j": pool.submit(available, self.graph.verify_connectivity),
            }
            return {name: result.result() for name, result in checks.items()}

    def close(self) -> None:
        self.sql.dispose()
        if self.analytics_sql is not None:
            self.analytics_sql.dispose()
        self.graph.close()
