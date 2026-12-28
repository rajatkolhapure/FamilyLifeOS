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
    """Return the position of the first entry that fails verification, or None when the chain is intact."""
    rows = await connection.fetch("SELECT * FROM core.audit_log WHERE family_id = $1 ORDER BY chain_seq", family_id)
    previous = None
    for position, row in enumerate(rows, start=1):
        expected = entry_hash(row["log_id"], row["user_id"], row["action"], row["details"], previous)
        if (row["chain_seq"], row["previous_hash"], row["current_hash"]) != (position, previous, expected):
            return position
        previous = row["current_hash"]
    return None
