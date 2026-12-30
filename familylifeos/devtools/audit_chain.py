"""Write and verify audit rows exactly as Data Model section 3.18 and query Q12 describe.

This exists to try the specified protocol against a real database. WP-23 builds the product version
in familylifeos.kernel.audit, with typed payloads, and this file goes away then.
"""

import hashlib
import json
import uuid
from typing import Any

import asyncpg


async def use_json(connection: asyncpg.Connection) -> None:
    """Let asyncpg pass dicts to jsonb parameters and return them from jsonb columns."""
    await connection.set_type_codec("jsonb", schema="pg_catalog", encoder=json.dumps, decoder=json.loads)


def entry_hash(
    log_id: uuid.UUID, user_id: uuid.UUID, action: str, details: dict[str, Any], previous: str | None
) -> str:
    canonical = json.dumps(details, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{log_id}{user_id}{action}{canonical}{previous or ''}".encode()).hexdigest()


async def append(
    connection: asyncpg.Connection, family_id: uuid.UUID, user_id: uuid.UUID, action: str, details: dict[str, Any]
) -> None:
    """Append one row. Call it inside the transaction that makes the change the row describes."""
    previous = await connection.fetchval("SELECT core.fn_lock_audit_tail($1)", family_id)
    log_id = uuid.uuid4()
    await connection.execute(
        "SELECT core.fn_append_audit($1, $2, $3, $4, $5, NULL, $6, $7)",
        *(log_id, family_id, user_id, action, details, previous),
        entry_hash(log_id, user_id, action, details, previous),
    )


async def first_broken_entry(connection: asyncpg.Connection, family_id: uuid.UUID) -> int | None:
    """Return the position of the first entry that fails verification, or None when the chain is intact.

    The chain must also end where the family's chain head says. If entries are missing at the end, the
    position is that of the first missing one. Do not call this inside another transaction: both reads
    need one snapshot, or an entry appended in between would look like tampering.
    """
    async with connection.transaction(isolation="repeatable_read", readonly=True):
        head = await connection.fetchrow("SELECT * FROM core.audit_chain_heads WHERE family_id = $1", family_id)
        rows = await connection.fetch("SELECT * FROM core.audit_log WHERE family_id = $1 ORDER BY chain_seq", family_id)
    last_seq, last_hash = (head["last_seq"], head["last_hash"]) if head else (0, None)
    previous = None
    for position, row in enumerate(rows, start=1):
        expected = entry_hash(row["log_id"], row["user_id"], row["action"], row["details"], previous)
        if (row["chain_seq"], row["previous_hash"], row["current_hash"]) != (position, previous, expected):
            return position
        previous = row["current_hash"]
    if last_seq != len(rows):
        return min(last_seq, len(rows)) + 1
    return None if last_hash == previous else len(rows)
