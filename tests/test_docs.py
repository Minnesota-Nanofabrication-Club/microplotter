"""The code is documented and the generated code reference is up to date (rules in CONTRIB.md)."""

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load_generator():
    """Import ``scripts/gen_api_docs.py`` as a module."""
    spec = importlib.util.spec_from_file_location("gen_api_docs", ROOT / "scripts" / "gen_api_docs.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up here
    spec.loader.exec_module(module)
    return module


def test_every_module_class_and_function_is_documented():
    problems = load_generator().problems()
    assert not problems, "add docstrings / JSDoc comments:\n" + "\n".join(problems)


@pytest.mark.skipif(not (ROOT / "docs" / "src").is_dir(), reason="docs/ is not deployed to the Pi")
def test_code_reference_is_up_to_date():
    pytest.importorskip("sphinx_markdown_builder", reason="Sphinx is in the docs group: uv run --group docs pytest")
    generator = load_generator()
    stale = [name for name, text in generator.pages().items()
             if not (generator.OUT / name).is_file() or (generator.OUT / name).read_text(encoding="utf-8") != text]
    assert not stale, f"run `make api-docs` and commit: {', '.join(stale)}"


def test_docstring_markup_converts_to_markdown():
    convert = load_generator().rst_to_markdown
    text = convert("Use :class:`~backend.Hardware` and ``x < 1``::\n\n    from backend import Hardware\n")
    assert text.startswith("Use `Hardware` and `x < 1`:")
    assert "```python\nfrom backend import Hardware\n```" in text
    table = convert("=====  =====\nA      B\n=====  =====\n``a``  long\n       text\n=====  =====")
    assert "| A | B |" in table and "| `a` | long text |" in table
