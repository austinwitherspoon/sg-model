"""Sphinx configuration for the sg-model documentation.

Build locally with ``uv run sphinx-build -W -b html docs docs/_build/html``.
"""

from importlib.metadata import version as get_package_version

project = "sg-model"
author = "Austin Witherspoon"
copyright = "2026, Austin Witherspoon"
release = get_package_version("sg-model")
if release == "0.0.0":
    release = "development"
version = ".".join(release.split(".")[:2])

extensions = [
    "myst_parser",
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",
    "sphinx.ext.intersphinx",
    "sphinx.ext.viewcode",
]

source_suffix = {".rst": "restructuredtext", ".md": "markdown"}
exclude_patterns = ["_build"]

# --- MyST (Markdown) ---------------------------------------------------------
myst_enable_extensions = ["colon_fence", "deflist"]
myst_heading_anchors = 3

# --- API reference -----------------------------------------------------------
autodoc_member_order = "bysource"
autodoc_typehints = "signature"
autodoc_default_options = {
    "members": True,
    "show-inheritance": True,
}
napoleon_google_docstring = True
napoleon_numpy_docstring = False

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
    "pydantic": ("https://docs.pydantic.dev/latest", None),
}

# --- HTML output -------------------------------------------------------------
html_theme = "furo"
html_title = f"sg-model {release}"
