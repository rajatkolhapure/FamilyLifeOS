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
    assert {query.section for query in queries} == {*(f"Q{n}" for n in range(1, 13)), "7.1", "7.3", "7.4"}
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
        ("DELETE FROM audit_log WHERE family_id = $1 AND chain_seq = 3", 3),
        ("DELETE FROM audit_log WHERE family_id = $1", 1),
        ("DELETE FROM audit_chain_heads WHERE family_id = $1", 1),
        ("UPDATE audit_chain_heads SET last_seq = 2 WHERE family_id = $1", 3),
        ("UPDATE audit_chain_heads SET last_hash = 'x' WHERE family_id = $1", 3),
    ],
)
async def test_verification_finds_changed_history(connect: Connect, change: str, position: int) -> None:
    connection = await connect()
    for _ in range(3):
        await append(connection)
    await connection.execute(change, demo.SHARMAS)
    assert await audit_chain.first_broken_entry(connection, demo.SHARMAS) == position


async def test_an_empty_chain_is_intact(connect: Connect) -> None:
    connection = await connect()
    assert await audit_chain.first_broken_entry(connection, demo.SHARMAS) is None  # no head yet
    await connection.fetchval("SELECT fn_lock_audit_tail($1)", demo.SHARMAS)
    assert await audit_chain.first_broken_entry(connection, demo.SHARMAS) is None  # a head that was never used


async def test_verification_ignores_an_entry_appended_while_it_reads(connect: Connect) -> None:
    connection, writer = await connect(), await connect()
    await append(connection)
    fetchrow = connection.fetchrow

    class AppendsAfterTheHeadIsRead:
        transaction, fetch = connection.transaction, connection.fetch

        async def fetchrow(self, *arguments: object) -> asyncpg.Record | None:
            head = await fetchrow(*arguments)
            await append(writer)
            return head

    assert await audit_chain.first_broken_entry(AppendsAfterTheHeadIsRead(), demo.SHARMAS) is None
    await assert_linear_chain(connection, 2)


async def test_audit_ownership_installs_without_a_superuser(postgres_url: str) -> None:
    name = f"test_{uuid.uuid4().hex}"
    admin = await asyncpg.connect(postgres_url)
    if not await admin.fetchval("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'test_migration')"):
        await admin.execute("CREATE ROLE test_migration LOGIN CREATEROLE NOSUPERUSER")
    await admin.execute(f"ALTER ROLE test_migration PASSWORD '{name}'")
    await admin.execute(f"CREATE DATABASE {name} OWNER test_migration")
    migration = await asyncpg.connect(postgres_url, database=name, user="test_migration", password=name)
    server = await asyncpg.connect(postgres_url, database=name)
    try:
        await data_model.build(migration)
        blocks = data_model.read_blocks(data_model.SPEC.read_text(encoding="utf-8"))
        (ownership,) = [block.sql for block in blocks if block.section == "9.4"]
        await migration.execute(ownership)

        owners = await server.fetch(
            "SELECT pg_get_userbyid(proowner) AS owner FROM pg_proc "
            "WHERE proname IN ('fn_lock_audit_tail', 'fn_append_audit')"
        )
        assert [row["owner"] for row in owners] == ["familylifeos_audit_owner"] * 2
        for forbidden in (
            "has_schema_privilege('familylifeos_audit_owner', 'core', 'CREATE')",
            "has_table_privilege('familylifeos_audit_owner', 'core.audit_log', 'UPDATE, DELETE')",
            "pg_has_role('test_migration', 'familylifeos_audit_owner', 'USAGE')",
            "has_table_privilege('familylifeos_app', 'core.audit_log', 'INSERT, UPDATE, DELETE')",
            "has_table_privilege('familylifeos_app', 'core.audit_chain_heads', 'SELECT')",
        ):
            assert await server.fetchval(f"SELECT {forbidden}") is False, forbidden

        await audit_chain.use_json(server)
        await server.execute("SET ROLE familylifeos_app")
        async with server.transaction():
            await append(server)
        await server.execute("SET ROLE familylifeos_audit_verifier")
        assert await audit_chain.first_broken_entry(server, demo.SHARMAS) is None
        head = "SELECT last_seq FROM core.audit_chain_heads WHERE family_id = $1"
        assert await server.fetchval(head, demo.SHARMAS) == 1
    finally:
        await migration.close()
        await server.close()
        await admin.execute(f"DROP DATABASE {name}")
        await admin.close()


async def purge(connection: asyncpg.Connection, user_id: uuid.UUID) -> None:
    """Run the two evidence statements of Data Model section 7.1 for one person, through COMMIT."""
    blocks = data_model.read_blocks(data_model.SPEC.read_text(encoding="utf-8"))
    statements = [query.sql for query in data_model.operational_queries(blocks) if query.section == "7.1"]
    assert len(statements) == 2
    async with connection.transaction():
        for statement in statements:
            await connection.execute(statement, demo.SHARMAS, user_id)


async def nanis_consent(connection: asyncpg.Connection) -> uuid.UUID:
    """Give Nani a health consent that Priya, her primary proxy, granted. Returns the handle's id."""
    await connection.execute(
        "INSERT INTO consent_ui_disclosures (purpose_code, version, disclosure_text, data_types_summary, "
        "is_material_change, changed_by, change_rationale) "
        "VALUES ('ABHA_PRESCRIPTION', '1.0.0', 'Test', ARRAY['Test'], FALSE, 'test', 'test')"
    )
    handle = await connection.fetchval(
        "INSERT INTO consent_handles (user_id, family_id, provider, external_consent_id, status, granted_at, "
        "expires_at, data_scope) VALUES ($1, $2, 'ABHA', 'made-up-id', 'active', NOW(), NOW() + INTERVAL '1 day', $3) "
        "RETURNING consent_id",
        *(demo.NANI, demo.SHARMAS, {"scope": 1}),
    )
    await connection.execute(
        "INSERT INTO consent_records (user_id, family_id, purpose_code, status, granted_at, expires_at, "
        "consent_handle_id, granted_scope, consent_ui_version, proxy_consent_user_id) "
        "VALUES ($1, $2, 'ABHA_PRESCRIPTION', 'active', NOW(), NOW() + INTERVAL '1 day', $3, $4, '1.0.0', $5)",
        *(demo.NANI, demo.SHARMAS, handle, {"scope": 1}, demo.PRIYA),
    )
    return handle


async def consent(connection: asyncpg.Connection, handle: uuid.UUID) -> asyncpg.Record:
    return await connection.fetchrow(
        "SELECT r.granted_scope, h.external_consent_id, h.data_scope, h.status, h.erased_at IS NOT NULL AS erased "
        "FROM consent_records r JOIN consent_handles h "
        "ON h.consent_id = r.consent_handle_id AND h.family_id = r.family_id "
        "WHERE h.consent_id = $1 AND h.family_id = $2",
        *(handle, demo.SHARMAS),
    )


async def test_purging_the_subject_empties_the_consent_and_keeps_the_row(connect: Connect) -> None:
    connection = await connect()
    handle = await nanis_consent(connection)
    await purge(connection, demo.NANI)
    assert tuple(await consent(connection, handle)) == ({}, f"erased:{handle}", {}, "revoked", True)


async def test_purging_only_the_proxy_leaves_the_dependants_consent_alone(connect: Connect) -> None:
    connection = await connect()
    handle = await nanis_consent(connection)
    await purge(connection, demo.PRIYA)
    assert tuple(await consent(connection, handle)) == ({"scope": 1}, "made-up-id", {"scope": 1}, "active", False)


async def test_a_pending_revocation_delays_only_the_handles_erasure(connect: Connect) -> None:
    connection = await connect()
    handle = await nanis_consent(connection)
    queue = (
        "INSERT INTO offline_task_queue (family_id, user_id, task_type, payload) "
        "VALUES ($1, $2, 'CONSENT_REVOKE', $3) RETURNING task_id"
    )
    revocation = await connection.fetchval(queue, demo.SHARMAS, demo.NANI, {"consent_handle_id": str(handle)})
    unrelated = await connection.fetchval(queue, demo.SHARMAS, demo.PRIYA, {"consent_handle_id": str(uuid.uuid4())})
    await purge(connection, demo.NANI)
    waiting = await consent(connection, handle)
    assert (waiting["granted_scope"], waiting["external_consent_id"], waiting["erased"]) == ({}, "made-up-id", False)
    done = "UPDATE offline_task_queue SET status = 'succeeded' WHERE task_id = $1 AND family_id = $2"
    assert await connection.execute(done, revocation, demo.SHARMAS) == "UPDATE 1"
    await purge(connection, demo.NANI)
    assert (await consent(connection, handle))["erased"]
    status = "SELECT status FROM offline_task_queue WHERE task_id = $1 AND family_id = $2"
    assert await connection.fetchval(status, unrelated, demo.SHARMAS) == "pending"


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
