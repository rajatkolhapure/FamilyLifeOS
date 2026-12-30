"""The import contracts in pyproject.toml must break on a violation, not only pass on an empty tree."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A throwaway copy of the packages and their contracts, holding two empty modules."""
    for package in ("familylifeos", "modules"):
        shutil.copytree(ROOT / package, tmp_path / package, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(ROOT / "pyproject.toml", tmp_path)
    for name in ("alpha", "beta"):
        (tmp_path / "modules" / name).mkdir()
        (tmp_path / "modules" / name / "__init__.py").touch()
    return tmp_path


def run_python(tree: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run Python in the copy. UTF-8 mode because import-linter's banner cannot be encoded in a Windows code page."""
    command = [sys.executable, "-X", "utf8", *args]
    return subprocess.run(command, cwd=tree, capture_output=True, encoding="utf-8", check=False)


def lint_imports(tree: Path) -> subprocess.CompletedProcess[str]:
    code = "from importlinter.cli import lint_imports_command; lint_imports_command()"
    return run_python(tree, "-c", code, "--no-cache")


def test_clean_tree_keeps_every_contract(tree: Path) -> None:
    result = lint_imports(tree)
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize(
    ("file", "statement", "contract"),
    [
        ("modules/alpha/agent.py", "import familylifeos.kernel", "Modules do not import the kernel"),
        ("modules/alpha/agent.py", "import modules.beta", "Modules do not import each other"),
        ("familylifeos/sdk/envelope.py", "import familylifeos.kernel", "The SDK does not import the kernel"),
    ],
)
def test_violation_breaks_its_contract(tree: Path, file: str, statement: str, contract: str) -> None:
    (tree / file).write_text(statement + "\n", encoding="utf-8")
    result = lint_imports(tree)
    assert result.returncode != 0
    assert f"{contract} BROKEN" in result.stdout


@pytest.mark.parametrize("line", ["import importlib", "from importlib import import_module", "x = __import__('os')"])
def test_dynamic_import_in_a_module_is_reported(tree: Path, line: str) -> None:
    (tree / "modules/alpha/agent.py").write_text(line + "\n", encoding="utf-8")
    result = run_python(tree, str(ROOT / "tools" / "check_importlib.py"), "modules")
    assert result.returncode == 1
    assert f"modules/alpha/agent.py:1: {line}" in result.stdout
