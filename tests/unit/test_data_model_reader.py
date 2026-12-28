import pytest

from familylifeos.devtools.data_model import (
    SCHEMA_ORDER,
    Block,
    SpecError,
    operational_queries,
    read_blocks,
    schema_blocks,
)


def test_blocks_carry_the_section_they_sit_in() -> None:
    text = "### 3.1 families\n```sql\nCREATE TABLE a ();\n```\n### Q1 — Members\n```text\nSELECT 1;\n```\n```python\nx\n```"
    assert read_blocks(text) == [Block("3.1", "CREATE TABLE a ();"), Block("Q1", "SELECT 1;")]


def test_schema_runs_in_the_documented_order() -> None:
    blocks = [Block(section, "") for section in sorted(SCHEMA_ORDER)]
    assert [block.section for block in schema_blocks(blocks)] == list(SCHEMA_ORDER)


@pytest.mark.parametrize("sections", [[*SCHEMA_ORDER, "3.19"], SCHEMA_ORDER[1:]])
def test_an_added_or_missing_section_is_an_error(sections: list[str]) -> None:
    with pytest.raises(SpecError):
        schema_blocks([Block(section, "") for section in sections])


def test_queries_drop_comments_pseudocode_and_abbreviated_statements() -> None:
    sql = "-- first; comment\nSELECT 1;\n# loop\nSELECT ... FROM b;\nUPDATE a SET b = 1;"
    blocks = [Block("Q9", sql), Block("3.1", "SELECT 2;")]
    assert operational_queries(blocks) == [Block("Q9", "SELECT 1"), Block("Q9", "UPDATE a SET b = 1")]
