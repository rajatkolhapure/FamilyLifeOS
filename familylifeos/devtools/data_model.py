"""Read the SQL out of docs/specs/Data_Model_Schema.md and run it.

The document is the contract, so its own SQL is what gets executed. There is no second copy here
that could drift from it. The Alembic migration (WP-19) will be compared with this result.
"""

import re
from pathlib import Path
from typing import NamedTuple

import asyncpg

SPEC = Path(__file__).resolve().parents[2] / "docs" / "specs" / "Data_Model_Schema.md"

# Data Model section 9.4: tables first (disclosures before the consent records that reference them),
# then the updated_at triggers, the views, the audit functions and the seed.
SCHEMA_ORDER = (
    *("3.1", "3.2", "3.3", "3.4", "3.5", "3.6", "3.7", "3.8", "3.9"),
    *("3.11", "3.13", "3.12", "3.14", "3.15", "3.16"),
    *("3.10", "3.17", "3.18"),
)
SEED_SECTION = "8"

HEADING = re.compile(r"^#{2,3} (?P<number>\d+(?:\.\d+)?|Q\d+)\b")
STATEMENT = re.compile(r"^(?:SELECT|INSERT|UPDATE|DELETE)\b")


class Block(NamedTuple):
    section: str
    sql: str


class SpecError(Exception):
    """The document no longer has the shape this reader expects, or its SQL failed."""


def read_blocks(text: str) -> list[Block]:
    """Return the fenced sql and text blocks with the number of the section each one sits in."""
    blocks: list[Block] = []
    section, fence, lines = "", False, []
    for line in text.splitlines():
        if fence:
            if line.strip() == "```":
                blocks.append(Block(section, "\n".join(lines)))
                fence = False
            else:
                lines.append(line)
        elif line.strip() in ("```sql", "```text"):
            fence, lines = True, []
        elif heading := HEADING.match(line):
            section = heading["number"]
    return blocks


def schema_blocks(blocks: list[Block]) -> list[Block]:
    """Return the DDL in the order it must run. A section the order does not know is an error, never skipped."""
    ddl = {block.section: block for block in blocks if block.section.startswith("3.")}
    if set(ddl) != set(SCHEMA_ORDER):
        changed = sorted(set(ddl) ^ set(SCHEMA_ORDER))
        raise SpecError(f"SCHEMA_ORDER and the Data Model disagree about sections {changed}")
    return [ddl[section] for section in SCHEMA_ORDER]


def operational_queries(blocks: list[Block]) -> list[Block]:
    """Return every statement of the section 5 queries and the section 7 jobs, without comments.

    Statements the document abbreviates with "..." are left out, because they are not SQL.
    """
    queries = []
    for block in blocks:
        if not block.section.startswith(("Q", "7.")):
            continue
        for statement in re.sub(r"--.*", "", block.sql).split(";"):
            sql = statement.strip()
            if STATEMENT.match(sql) and "..." not in sql:
                queries.append(Block(block.section, sql))
    return queries


async def build(connection: asyncpg.Connection, text: str | None = None) -> None:
    """Create schema core and the Sharma family in an empty database, straight from the document."""
    blocks = read_blocks(SPEC.read_text(encoding="utf-8") if text is None else text)
    seed = [block for block in blocks if block.section == SEED_SECTION]
    await connection.execute("CREATE SCHEMA core")
    await connection.execute("SET search_path = core, public")
    for block in schema_blocks(blocks) + seed:
        try:
            await connection.execute(block.sql)
        except asyncpg.PostgresError as error:
            raise SpecError(f"Data Model section {block.section} does not run: {error}") from error
