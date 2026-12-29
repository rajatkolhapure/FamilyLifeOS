"""The Data Model's own SQL, run on the database it targets.

The audit cases are the ones Data Model section 3.18 requires. They test the two database functions,
not a kernel writer, so they do not carry invariant names.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable

import asyncpg
import pytest

from familylifeos.devtools import audit_chain, data_model, demo

Connect = Callable[[], Awaitable[asyncpg.Connection]]


@pytest.fixture
async def connect(postgres_url: str) -> AsyncIterator[Connect]:
    """Open connections to a database of this test's own, built from the document."""
    name = f"test_{uuid.uuid4().hex}"
    admin = await asyncpg.connect(postgres_url)
    await admin.execute(f"CREATE DATABASE {name}")
    opened: list[asyncpg.Connection] = []

    async def open_connection() -> asyncpg.Connection:
        connection = await asyncpg.connect(postgres_url, database=name)
        opened.append(connection)
        await connection.execute("SET search_path = core, public")
        await audit_chain.use_json(connection)
        return connection

    await data_model.build(await open_connection())
    yield open_connection
    for connection in opened:
        await connection.close()
    await admin.execute(f"DROP DATABASE {name}")
    await admin.close()


async def append(connection: asyncpg.Connection) -> None:
    await audit_chain.append(connection, demo.SHARMAS, demo.PRIYA, "ROLE_CHANGED", {"user_id": str(demo.NANI)})


async def entries(connection: asyncpg.Connection, family_id: uuid.UUID) -> list[asyncpg.Record]:
    return await connection.fetch("SELECT * FROM audit_log WHERE family_id = $1 ORDER BY chain_seq", family_id)


async def assert_linear_chain(connection: asyncpg.Connection, length: int) -> None:
    assert await audit_chain.first_broken_entry(connection, demo.SHARMAS) is None
    assert len(await entries(connection, demo.SHARMAS)) == length


async def add_second_family(connection: asyncpg.Connection) -> uuid.UUID:
    """Create another made-up family with three audit entries of its own."""
    family_id, user_id = uuid.uuid4(), uuid.uuid4()
    await connection.execute("INSERT INTO families (family_id, family_name) VALUES ($1, 'Second Family')", family_id)
    await connection.execute(
        "INSERT INTO users (user_id, family_id, display_name, role) VALUES ($1, $2, 'Someone Else', 'managed')",
        *(user_id, family_id),
    )
    for _ in range(3):
        await audit_chain.append(connection, family_id, user_id, "ROLE_CHANGED", {"user_id": str(user_id)})
    return family_id


async def test_seed_holds_the_five_sharmas(connect: Connect) -> None:
    connection = await connect()
    assert await connection.fetchval("SELECT count(*) FROM users WHERE family_id = $1", demo.SHARMAS) == 5


async def test_every_operational_query_matches_the_schema(connect: Connect) -> None:
    connection = await connect()
    queries = data_model.operational_queries(data_model.read_blocks(data_model.SPEC.read_text(encoding="utf-8")))
    assert {query.section for query in queries} == {*(f"Q{n}" for n in range(1, 13)), "7.3", "7.4"}
    for query in queries:
        await connection.prepare(query.sql)  # PostgreSQL checks every table, column and type here


@pytest.mark.parametrize("existing", [0, 1])
async def test_a_second_writer_waits_and_continues_the_chain(connect: Connect, existing: int) -> None:
    first, second = await connect(), await connect()
    for _ in range(existing):
        await append(first)

    async def write_second() -> None:
        async with second.transaction():
            await append(second)

    async with first.transaction():
        await append(first)
        waiting = asyncio.create_task(write_second())
        blocked = "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE pid = $1 AND NOT granted)"
        async with asyncio.timeout(10):
            while not await first.fetchval(blocked, second.get_server_pid()):
                await asyncio.sleep(0)
    await waiting
    await assert_linear_chain(first, existing + 2)


async def test_two_rows_in_one_transaction(connect: Connect) -> None:
    connection = await connect()
    async with connection.transaction():
        await append(connection)
        await append(connection)
    await assert_linear_chain(connection, 2)


async def test_a_callers_own_audit_log_table_captures_nothing(connect: Connect) -> None:
    connection = await connect()
    await connection.execute("CREATE TEMP TABLE audit_log (LIKE core.audit_log)")
    await connection.execute("SET search_path = pg_temp, core")
    await append(connection)
    assert await connection.fetchval("SELECT count(*) FROM pg_temp.audit_log") == 0
    assert await connection.fetchval("SELECT count(*) FROM core.audit_log") == 1


async def test_a_hash_computed_against_an_old_head_is_refused(connect: Connect) -> None:
    connection = await connect()
    await append(connection)
    statement = "SELECT fn_append_audit(gen_random_uuid(), $1, $2, 'ROLE_CHANGED', '{}', NULL, NULL, 'x')"
    with pytest.raises(asyncpg.RaiseError, match="AUDIT_CHAIN_HEAD_MISMATCH"):
        await connection.execute(statement, demo.SHARMAS, demo.PRIYA)


@pytest.mark.parametrize(
    ("change", "position"),
    [
        ("UPDATE audit_log SET details = '{}' WHERE family_id = $1 AND chain_seq = 2", 2),
        ("DELETE FROM audit_log WHERE family_id = $1 AND chain_seq = 2", 2),
    ],
)
async def test_verification_finds_changed_history(connect: Connect, change: str, position: int) -> None:
    connection = await connect()
    for _ in range(3):
        await append(connection)
    await connection.execute(change, demo.SHARMAS)
    assert await audit_chain.first_broken_entry(connection, demo.SHARMAS) == position


async def test_the_demo_changes_only_the_sharmas_entries(connect: Connect) -> None:
    connection = await connect()
    other = await add_second_family(connection)
    before = await entries(connection, other)
    await demo.show_audit_chain(connection)
    assert await entries(connection, other) == before
    assert await audit_chain.first_broken_entry(connection, other) is None
    assert await audit_chain.first_broken_entry(connection, demo.SHARMAS) == 2


async def test_demo_runs(postgres_url: str, capsys: pytest.CaptureFixture[str]) -> None:
    await demo.run(postgres_url)
    printed = capsys.readouterr().out
    assert "every entry checks out" in printed
    assert "entry 2 has been changed" in printed
