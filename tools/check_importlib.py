"""Fail when code under modules/ mentions a dynamic import.

import-linter reads static imports only, so importlib or __import__ would let a module reach the
kernel unseen (Module Registry OI-5). Any mention needs a reviewer, so a comment counts too.

Usage: python tools/check_importlib.py [folder]
"""

import re
import sys
from pathlib import Path

DYNAMIC_IMPORT = re.compile(r"\b(importlib|__import__)\b")


def find_dynamic_imports(folder: Path) -> list[str]:
    """Return one "path:line: text" entry per line that mentions a dynamic import."""
    hits = []
    for path in sorted(folder.rglob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if DYNAMIC_IMPORT.search(line):
                hits.append(f"{path.as_posix()}:{number}: {line.strip()}")
    return hits


def main() -> int:
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "modules")
    if not folder.is_dir():
        print(f"check_importlib: no such folder: {folder}", file=sys.stderr)
        return 2
    hits = find_dynamic_imports(folder)
    for hit in hits:
        print(hit)
    if hits:
        print("check_importlib: dynamic imports in modules/ need a reviewer (Module Registry OI-5)", file=sys.stderr)
        return 1
    print("check_importlib: no dynamic imports")
    return 0


if __name__ == "__main__":
    sys.exit(main())
