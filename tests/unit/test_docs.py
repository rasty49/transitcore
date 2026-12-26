"""The documentation must work: every Python block runs and every shown output is real."""

from __future__ import annotations

import re
import runpy
from pathlib import Path

import pytest

from transitcore.cli import main

ROOT = Path(__file__).parents[2]
BLOCKS = [
    pytest.param(block, id=f"{page}-{number}")
    for page in ("README.md", "docs/guide.md")
    for number, block in enumerate(
        re.findall(r"```python\n(.*?)```", (ROOT / page).read_text(encoding="utf-8"), re.DOTALL)
    )
]


@pytest.mark.parametrize("block", BLOCKS)
def test_python_examples_run(block: str) -> None:
    exec(compile(block, "example", "exec"), {"__name__": "__main__"})


def test_shown_output_is_real(capsys: pytest.CaptureFixture[str]) -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    command = re.search(r"uv run transitcore (journeys .*--provider demo.*)", readme)
    assert command
    main(command[1].split())
    assert capsys.readouterr().out.strip() in readme


def test_reference_is_up_to_date() -> None:
    build = runpy.run_path(str(ROOT / "tools" / "build_reference.py"))["build"]
    text = (ROOT / "docs" / "reference.md").read_text(encoding="utf-8")
    assert text == build(), "run: uv run python tools/build_reference.py"


def test_links_between_pages_exist() -> None:
    for page in (ROOT / "README.md", *(ROOT / "docs").glob("*.md")):
        for link in re.findall(r"\]\((?!https?:)([^)#]+)", page.read_text(encoding="utf-8")):
            assert (page.parent / link).exists(), f"{page.name} links to {link}"
