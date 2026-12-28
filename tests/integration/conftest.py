"""Containers shared by the integration tests. Docker must be running."""

from collections.abc import Iterator

import pytest
from testcontainers.community.postgres import PostgresContainer


@pytest.fixture(scope="session")
def postgres_url() -> Iterator[str]:
    """A PostgreSQL 15 server, the version the Data Model targets. Tests create their own databases on it."""
    with PostgresContainer("postgres:15", driver=None) as server:
        yield server.get_connection_url()
