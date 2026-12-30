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
STATEMENT = re.compile(r"^(?:WITH|SELECT|INSERT|UPDATE|DELETE)\b", re.IGNORECASE)

# The only two things in the query sections that are not complete SQL: the second page of Q8, which
# starts "SELECT ...", and the Python loop of Q12, whose lines start with "#".
ABBREVIATED_SECTION = "Q8"
PSEUDOCODE_SECTION = "Q12"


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
    ddl = [block for block in blocks if block.section.startswith("3.")]
    if changed := sorted({block.section for block in ddl} ^ set(SCHEMA_ORDER)):
        raise SpecError(f"SCHEMA_ORDER and the Data Model disagree about sections {changed}")
    return sorted(ddl, key=lambda block: SCHEMA_ORDER.index(block.section))  # stable: keeps the order in a section


def operational_queries(blocks: list[Block]) -> list[Block]:
    """Return every statement of the section 5 queries and the section 7 jobs, without comments.

    Anything else in those sections is an error, so a statement cannot drop out of the check unseen.
    """
    queries = []
    for block in blocks:
        if not block.section.startswith(("Q", "7.")):
            continue
        text = re.sub(r"--.*", "", block.sql)
        if block.section == PSEUDOCODE_SECTION:
            text = re.sub(r"(?m)^#.*", "", text)
        for sql in filter(None, map(str.strip, text.split(";"))):
            if block.section == ABBREVIATED_SECTION and sql.startswith("SELECT ..."):
                continue
            if not STATEMENT.match(sql) or "..." in sql:
                raise SpecError(f"Data Model section {block.section} holds something that is not a query: {sql[:60]!r}")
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
