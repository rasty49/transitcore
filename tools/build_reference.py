"""Write docs/reference.md from the signatures and docstrings: python tools/build_reference.py"""

from __future__ import annotations

import inspect
from enum import Enum
from pathlib import Path

from pydantic import BaseModel

import transitcore
from transitcore import Settings, TransitClient, TransitError

TARGET = Path(__file__).parents[1] / "docs" / "reference.md"


def build() -> str:
    exported = [getattr(transitcore, name) for name in transitcore.__all__]
    classes = [item for item in exported if inspect.isclass(item)]
    parts = [
        "# API reference",
        "Generated from the code by `tools/build_reference.py`. A test fails if it is out of date.",
        "## TransitClient",
        _doc(TransitClient),
        *(_method(name) for name, item in vars(TransitClient).items() if _is_method(name, item)),
        "## Errors",
        "Every error derives from `TransitError`, so one `except` catches them all.",
        _table(
            ("Error", "Meaning"),
            [(f"`{c.__name__}`", _first_line(c)) for c in classes if issubclass(c, TransitError)],
        ),
        "## Data models",
        "All models are immutable Pydantic models. Times are in UTC; `to_berlin()` converts them.",
    ]
    for model in classes:
        if issubclass(model, BaseModel) and model is not Settings:
            parts += [f"### {model.__name__}", _doc(model), _fields(model)]
    parts += ["## Fixed values"]
    for enum in classes:
        if issubclass(enum, Enum):
            values = ", ".join(f"`{member.value}`" for member in enum)
            parts += [f"**{enum.__name__}:** {values}"]
    parts += [
        "## Settings",
        "Environment variables, or arguments of `Settings(...)`.",
        _table(
            ("Variable", "Default", "Meaning"),
            [
                (f"`TRANSITCORE_{name.upper()}`", f"`{field.default!r}`", _flat(field.description))
                for name, field in Settings.model_fields.items()
            ],
        ),
    ]
    return "\n\n".join(part for part in parts if part) + "\n"


def _is_method(name: str, item: object) -> bool:
    return inspect.isfunction(item) and not name.startswith("_")


def _method(name: str) -> str:
    method = getattr(TransitClient, name)
    signature = inspect.signature(method)
    arguments = [str(p).replace("'", "") for p in signature.parameters.values() if p.name != "self"]
    keyword = [p.kind is p.KEYWORD_ONLY for p in signature.parameters.values() if p.name != "self"]
    if True in keyword:
        arguments.insert(keyword.index(True), "*")
    head = f"{name}({', '.join(arguments)})"
    if len(head) > 88:
        head = f"{name}(\n    " + ",\n    ".join(arguments) + ",\n)"
    code = f"```text\n{head}\n    -> {signature.return_annotation}\n```"
    return f"### {name}\n\n{code}\n\n{_doc(method)}"


def _fields(model: type[BaseModel]) -> str:
    rows: list[tuple[str, ...]] = [
        (
            f"`{name}`",
            _type(model.__annotations__.get(name, field.annotation)),
            _flat(field.description),
        )
        for name, field in model.model_fields.items()
    ]
    for name in vars(model):
        member = getattr(model, name)
        if isinstance(member, property) and member.fget:
            returns = inspect.signature(member.fget).return_annotation
            rows.append((f"`{name}`", _type(returns), _first_line(member)))
    return _table(("Field", "Type", "Meaning"), rows)


def _type(annotation: object) -> str:
    text = annotation if isinstance(annotation, str) else inspect.formatannotation(annotation)
    return f"`{text}`".replace("|", "\\|")


def _doc(item: object) -> str:
    """The docstring written for this item, not one inherited from Pydantic."""
    own = vars(item).get("__doc__") if inspect.isclass(item) else getattr(item, "__doc__", None)
    return inspect.cleandoc(own or "").replace("``", "`")


def _first_line(item: object) -> str:
    return _flat(_doc(item).split("\n\n")[0])


def _flat(text: str | None) -> str:
    return " ".join((text or "").replace("|", "\\|").replace("``", "`").split())


def _table(head: tuple[str, ...], rows: list[tuple[str, ...]]) -> str:
    lines = [head, tuple("---" for _ in head), *rows]
    return "\n".join(f"| {' | '.join(line)} |".replace("|  |", "| |") for line in lines)


if __name__ == "__main__":
    TARGET.write_text(build(), encoding="utf-8", newline="\n")
    print(f"Wrote {TARGET}")
