import asyncpg


async def test_server_is_postgresql_15(postgres_url: str) -> None:
    connection = await asyncpg.connect(postgres_url)
    try:
        assert connection.get_server_version().major == 15
    finally:
        await connection.close()
