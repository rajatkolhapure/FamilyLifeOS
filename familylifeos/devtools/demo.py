"""Build the specified database, look around the made-up Sharma family, and catch someone editing history."""

import uuid

import asyncpg

from familylifeos.devtools import audit_chain, data_model

SHARMAS = uuid.UUID("a0000000-0000-4000-8000-000000000001")
PRIYA = uuid.UUID("b0000000-0000-4000-8000-000000000002")
NANI = uuid.UUID("b0000000-0000-4000-8000-000000000004")


def heading(text: str) -> None:
    print(f"\n{text}\n{'-' * len(text)}")


async def run(url: str) -> None:
    connection = await asyncpg.connect(url)
    try:
        await data_model.build(connection)
        await audit_chain.use_json(connection)
        await show_family(connection)
        await show_access(connection)
        await show_audit_chain(connection)
    finally:
        await connection.close()


async def show_family(connection: asyncpg.Connection) -> None:
    tables = await connection.fetchval("SELECT count(*) FROM pg_tables WHERE schemaname = 'core'")
    print(f"Built {tables} tables from docs/specs/Data_Model_Schema.md. Every person below is made up.")

    heading("The Sharma family")
    members = (
        "SELECT display_name, role, is_child FROM users WHERE family_id = $1 AND deleted_at IS NULL ORDER BY user_id"
    )
    for person in await connection.fetch(members, SHARMAS):
        print(f"  {person['display_name']:<22}{person['role']}{' (child)' if person['is_child'] else ''}")

    heading("Nani has no phone. Who acts for her?")
    proxies = """
        SELECT g.proxy_rank, u.display_name, g.notify_timeout_mins
        FROM v_guardians g JOIN users u ON u.user_id = g.guardian_user_id
        WHERE g.family_id = $1 AND g.dependent_user_id = $2 AND g.basis = 'proxy' ORDER BY g.proxy_rank
    """
    for proxy in await connection.fetch(proxies, SHARMAS, NANI):
        print(f"  {proxy['proxy_rank']:<11}{proxy['display_name']}, {proxy['notify_timeout_mins']} minutes to respond")


async def show_access(connection: asyncpg.Connection) -> None:
    heading("Which roles may open which modules, once the family turns a module on?")
    access = """
        SELECT role, string_agg(module_id, ', ' ORDER BY module_id) AS modules
        FROM role_module_permissions WHERE can_access GROUP BY role ORDER BY count(*) DESC, role
    """
    for row in await connection.fetch(access):
        print(f"  {row['role']:<9}{row['modules']}")
    print("  Every other role gets nothing: access is denied unless a row grants it.")


async def verdict(connection: asyncpg.Connection) -> str:
    broken = await audit_chain.first_broken_entry(connection, SHARMAS)
    return "every entry checks out" if broken is None else f"entry {broken} has been changed"


async def show_audit_chain(connection: asyncpg.Connection) -> None:
    heading("What happens when a logged payment is edited in the database?")
    for rupees in (500, 1200, 800):
        async with connection.transaction():
            details = {"biller_id": "BESCOM", "amount_paise": rupees * 100}
            await audit_chain.append(connection, SHARMAS, PRIYA, "BILL_PAYMENT_EXECUTED", details)
    print(f"  Three made-up payments are logged, and {await verdict(connection)}.")

    forged = {"biller_id": "BESCOM", "amount_paise": 100}
    await connection.execute(
        "UPDATE audit_log SET details = $1 WHERE family_id = $2 AND chain_seq = 2", forged, SHARMAS
    )
    print("  Someone changes the second payment to 1 rupee.")
    print(f"  Checked again: {await verdict(connection)}.")
