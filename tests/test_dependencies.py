"""Every outside import is declared in requirements.txt, every declared package is imported, and the
README's Dependencies section names each one. The lists are read from the files themselves."""

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMPORT_OF = {}  # a package whose import has another name: package -> import


def imported(folder):
    own = {path.stem for path in folder.glob("*.py")}
    names = set()
    for path in folder.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                names.add(node.module.split(".")[0])
    return names - own - set(sys.stdlib_module_names)


def declared(text):
    lines = (line.split("#", 1)[0].strip() for line in text.splitlines())
    return {re.split(r"[<>=!~;\\[ ]", line, maxsplit=1)[0] for line in lines if line}


def test_the_manifest_and_the_imports_agree():
    packages = declared((ROOT / "requirements.txt").read_text(encoding="utf-8"))
    assert packages, "no package was read from requirements.txt"
    assert imported(ROOT) == {IMPORT_OF.get(p, p) for p in packages}


def test_the_readme_names_each_package():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    section = re.search(r"^## Dependencies\n(.*?)(?=^## |\Z)", readme, re.M | re.S)
    assert section, "the README has no Dependencies section"
    missing = [p for p in declared((ROOT / "requirements.txt").read_text(encoding="utf-8")) if f"`{p}`" not in section[1]]
    assert missing == []


def test_the_scan_sees_a_planted_import(tmp_path):
    (tmp_path / "a.py").write_text("import json\nimport b\nimport mystery.part\n")
    (tmp_path / "b.py").write_text("from other import thing\n")
    assert imported(tmp_path) == {"mystery", "other"}
    assert declared("av>=14.0.0\n# a note\nthing[extra]==1\n") == {"av", "thing"}
