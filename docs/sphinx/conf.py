"""Sphinx configuration for the Python code reference.

``scripts/gen_api_docs.py`` writes one ``automodule`` page per reference
section into a temporary folder and builds it with this configuration and the
``markdown`` builder (sphinx-markdown-builder). The Markdown is copied into
``docs/src/reference/``, where mdBook shows it with the rest of the book.

Autodoc imports the modules from the project's virtual environment, so run it
through uv: ``make api-docs``.
"""

project = "microplotter"
extensions = ["sphinx.ext.autodoc", "sphinx_markdown_builder"]

autodoc_default_options = {
    "members": True,          # public names only; private helpers are documented in the source
    "undoc-members": True,    # list them even if a docstring is missing (the test reports those)
    "show-inheritance": True,
    "member-order": "bysource",
    "ignore-module-all": True,  # a package lists only what it defines, not what it re-exports
}
autodoc_typehints = "signature"
autodoc_class_signature = "mixed"  # constructor arguments on the class line, no separate __init__
add_module_names = False           # each page is grouped by module already

# Optional extras that are not installed everywhere (desktop app, Pi GPIO).
autodoc_mock_imports = ["PySide6", "gpiozero", "lgpio"]

# Links in the Markdown output point to the source on GitHub, not to Sphinx pages.
markdown_http_base = ""
markdown_anchor_sections = True
markdown_anchor_signatures = True


def setup(app):
    """Teach the Markdown builder the one node it does not know.

    Sphinx marks the bare ``*`` of keyword-only arguments (``def f(a, *, b)``)
    as an abbreviation node; render its text as it is.
    """
    from sphinx_markdown_builder.translator import PREDEFINED_ELEMENTS

    PREDEFINED_ELEMENTS.setdefault("abbreviation", None)
