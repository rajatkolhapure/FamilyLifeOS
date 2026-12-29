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


def test_every_block_of_a_section_is_kept_in_document_order() -> None:
    blocks = [*(Block(section, "") for section in SCHEMA_ORDER), Block("3.1", "second"), Block("3.1", "third")]
    assert [block.sql for block in schema_blocks(blocks) if block.section == "3.1"] == ["", "second", "third"]


def test_queries_keep_every_statement_and_drop_comments() -> None:
    sql = "-- first; comment\nselect 1;\nWITH a AS (SELECT 2) SELECT * FROM a;\nUPDATE a SET b = 1;"
    expected = ["select 1", "WITH a AS (SELECT 2) SELECT * FROM a", "UPDATE a SET b = 1"]
    assert operational_queries([Block("Q9", sql), Block("3.1", "SELECT 2;")]) == [Block("Q9", s) for s in expected]


def test_the_known_abbreviation_and_pseudocode_are_exempt() -> None:
    blocks = [
        Block("Q8", "SELECT 1;\nSELECT ... FROM b;"),
        Block("Q12", "SELECT 2;\n# for row in rows: check(row); break"),
    ]
    assert operational_queries(blocks) == [Block("Q8", "SELECT 1"), Block("Q12", "SELECT 2")]


@pytest.mark.parametrize("second", ["SELCT 2", "SELECT ... FROM b", "# for row in rows", "SELECT a, ... FROM b"])
def test_an_unrecognised_statement_beside_a_good_one_is_an_error(second: str) -> None:
    with pytest.raises(SpecError, match="section Q7 .*" + second[:6]):
        operational_queries([Block("Q7", f"SELECT 1;\n{second};")])
