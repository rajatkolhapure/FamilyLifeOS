import importlib.util
from pathlib import Path

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[2] / "tools" / "docs_index.py"


def _load_docs_index():
    spec = importlib.util.spec_from_file_location("docs_index", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


docs_index = _load_docs_index()


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_read_header_extracts_title_status_and_last_change(tmp_path: Path) -> None:
    doc = _write(
        tmp_path / "docs" / "specs" / "sample.md",
        "# Sample Spec\n\n> **Status:** v1.2.3 CANONICAL · **Last content change:** 2026-04-15\n",
    )
    title, status, changed = docs_index.read_header(doc)
    assert title == "Sample Spec"
    assert status == "v1.2.3 CANONICAL · **Last content change:** 2026-04-15"
    assert changed == "2026-04-15"


def test_read_header_ignores_status_past_header_limit(tmp_path: Path) -> None:
    padding = "\n" * 14
    doc = _write(
        tmp_path / "docs" / "notes.md",
        f"{padding}**Status:** v0.1 DRAFT\n",
    )
    title, status, changed = docs_index.read_header(doc)
    assert title == "notes"
    assert status is None
    assert changed is None


def test_summarise_parses_version_state_and_truncates_long_notes() -> None:
    version, state_and_note = docs_index.summarise("v2.0.1 DRAFT, under review · extra")
    assert version == "v2.0.1"
    state, note = state_and_note.split(" | ", 1)
    assert state == "Draft, in review"
    assert note == "v2.0.1 DRAFT, under review"

    long_head = "a" * 130
    version2, truncated = docs_index.summarise(long_head)
    assert version2 == "—"
    state2, note2 = truncated.split(" | ", 1)
    assert state2 == "—"
    assert note2.endswith("…")
    assert len(note2) == 108


def test_build_index_groups_deterministically_and_flags_missing_status(tmp_path: Path) -> None:
    _write(
        tmp_path / "docs" / "INDEX.md",
        "# Old Index\n\n> **Status:** stale\n",
    )
    _write(
        tmp_path / "docs" / "specs" / "alpha.md",
        "# Alpha Spec\n\n> **Status:** v1.0 FROZEN · **Last content change:** 2026-01-01\n",
    )
    _write(
        tmp_path / "docs" / "strategy" / "vision.md",
        "# Vision\n\n> **Status:** v0.5 LIVING\n",
    )
    _write(
        tmp_path / "docs" / "runbooks" / "no_status.md",
        "# Missing Status\n\nBody text without a header status line.\n",
    )

    first_text, problems = docs_index.build_index(tmp_path)
    second_text, second_problems = docs_index.build_index(tmp_path)

    assert first_text == second_text
    assert problems == second_problems
    assert problems == [
        f"docs/runbooks/no_status.md: no '**Status:**' line in the first {docs_index.HEADER_LINES} lines"
    ]
    assert "Old Index" not in first_text
    assert first_text.index("## Strategy and product") < first_text.index("## Specifications")
    assert "| [Vision](strategy/vision.md) | v0.5 | Living | — | v0.5 LIVING |" in first_text
    assert "| [Alpha Spec](specs/alpha.md) | v1.0 | Frozen | 2026-01-01 | v1.0 FROZEN |" in first_text


def test_cli_writes_index_and_check_detects_staleness(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(
        tmp_path / "docs" / "specs" / "one.md",
        "# One\n\n> **Status:** v1.0 CANONICAL\n",
    )
    index_path = tmp_path / "docs" / "INDEX.md"

    # Missing index fails --check
    assert docs_index.main(["--root", str(tmp_path), "--check"]) == 1
    assert "out of date" in capsys.readouterr().err

    # Generating writes docs/INDEX.md with LF newlines and exits 0
    assert docs_index.main(["--root", str(tmp_path)]) == 0
    assert index_path.exists()
    assert "\r\n" not in index_path.read_bytes().decode("utf-8")
    assert "wrote docs/INDEX.md" in capsys.readouterr().out

    # Up-to-date index passes --check
    assert docs_index.main(["--root", str(tmp_path), "--check"]) == 0

    # Editing the generated index makes --check fail
    index_path.write_text("# tampered\n", encoding="utf-8")
    assert docs_index.main(["--root", str(tmp_path), "--check"]) == 1
    assert "out of date" in capsys.readouterr().err


def test_cli_returns_nonzero_when_document_lacks_status(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(tmp_path / "docs" / "broken.md", "# Broken Doc\n\nNo status line here.\n")
    assert docs_index.main(["--root", str(tmp_path)]) == 1
    assert "docs/broken.md" in capsys.readouterr().err
    assert (tmp_path / "docs" / "INDEX.md").exists()


def test_cli_check_fails_when_document_lacks_status_even_if_index_matches(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(tmp_path / "docs" / "broken.md", "# Broken Doc\n\nNo status line here.\n")
    # Write docs/INDEX.md so the generated file itself is up to date.
    assert docs_index.main(["--root", str(tmp_path)]) == 1
    capsys.readouterr()

    assert docs_index.main(["--root", str(tmp_path), "--check"]) == 1
    err = capsys.readouterr().err
    assert "docs/broken.md" in err
    assert "out of date" not in err
