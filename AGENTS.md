# AGENTS.md

Guidelines for anyone (human or AI agent) working on `sg-model`. Read this before making changes.

## What this project is

`sg-model` is an ORM-style library for Autodesk ShotGrid / Flow Production Tracking (still widely called "Shotgun"),
in the spirit of [SQLModel](https://sqlmodel.tiangolo.com/). Users define Shotgun entities as
[Pydantic](https://docs.pydantic.dev/) models and use them to query, create, update, and delete data through the
official [`shotgun_api3`](https://github.com/shotgunsoftware/python-api) client.

Our users are pipeline TDs and developers at studios. Many are not Python experts. **The library must be incredibly
easy to use.** If a feature is hard to explain in a short docs example, the design is probably wrong.

## Guiding principles

1. **Simple and obvious beats clever and flexible.** Prefer one clear way to do something. Don't add configuration
   options, abstraction layers, plugin systems, or generic machinery until a real use case requires them.
2. **Feel like Pydantic and SQLModel.** Users should be able to guess the API from what they already know. Reuse
   familiar names and patterns rather than inventing new ones.
3. **Types are part of the interface.** Public APIs must type-check cleanly for users and give good editor
   autocompletion. Avoid `Any` in public signatures unless there is truly no better option.
4. **Fail loudly and helpfully.** Raise specific exceptions with messages that tell the user what went wrong and how to
   fix it. Never silently swallow errors or return ambiguous values.
5. **Thin over `shotgun_api3`.** Don't reimplement what the official client already does well. Our value is in typing,
   validation, and ergonomics.
6. **Small public surface.** Everything not exported from `sg_model/__init__.py` (or documented) is private. Prefix
   internal modules and helpers with `_` when in doubt.

## Project layout

```
src/sg_model/       # library source (src layout)
tests/unit/         # fast, isolated tests, no network
tests/integration/  # end-to-end tests against fake-sg and (optionally) a live site
docs/               # Sphinx documentation (GitHub Pages on release, and Read the Docs)
pyproject.toml      # project metadata, dependencies, and tool configuration
```

## Tooling

We use [uv](https://docs.astral.sh/uv/) for everything. Don't use `pip` directly or add `requirements.txt` files.

| Task                   | Command                                                    |
| ---------------------- | ---------------------------------------------------------- |
| Install / sync deps    | `uv sync`                                                  |
| Add a dependency       | `uv add <pkg>` (or `uv add --dev <pkg>` for dev tools)     |
| Run tests + coverage   | `uv run pytest`                                            |
| Unit tests only        | `uv run pytest tests/unit`                                 |
| Lint                   | `uv run ruff check .`                                      |
| Format                 | `uv run ruff format .`                                     |
| Type check             | `uv run ty check`                                          |
| Build docs             | `uv run sphinx-build -W -b html docs docs/_build/html`     |
| All pre-commit hooks   | `uvx --python 3.11 pre-commit run --all-files`             |

**Before considering any change done, all of these must pass:** the pre-commit hooks (which include ruff check, ruff
format, and ty), the full test suite with coverage at or above the threshold, and a docs build with warnings treated
as errors (`-W`).

### Pre-commit

[pre-commit](https://pre-commit.com/) runs on every commit, and CI runs the same hooks
(`.pre-commit-config.yaml`), so a commit that passes locally passes the CI lint job. Set it up once per clone:

```bash
uv tool install --python 3.11 pre-commit
pre-commit install
```

pre-commit isn't a project dependency: some hooks need Python 3.11+, and our project environment uses 3.10.

The hooks:

- **ruff check / ruff format / ty:** run through `uv run`, so they use the exact versions pinned in `uv.lock`.
- **uv-lock:** keeps `uv.lock` in sync with `pyproject.toml`.
- **typos:** catches spelling mistakes in code, docs, and comments. If it flags a real word or Shotgun term, add it to
  `[tool.typos.default.extend-words]` in `pyproject.toml`.
- **check-jsonschema:** validates the GitHub Actions, Dependabot, and Read the Docs config files.
- **zizmor:** security checks for GitHub Actions workflows. Pin every action to a full commit hash with a version
  comment (`uses: actions/checkout@<sha> # v7.0.1`), use `persist-credentials: false` on checkouts, and reference
  workflows in this repo with `$/` (not `./`). Dependabot updates the pinned hashes weekly.
  The shared workflows owned in `sg-tools` intentionally use `@main` so both projects use the latest strategy.
- **pre-commit-hooks:** whitespace, end-of-file, LF line endings (also enforced by `.gitattributes`), valid
  YAML/TOML, merge conflict markers, large files, private keys, leftover debugger calls, and test file naming.

Run `uvx --python 3.11 pre-commit autoupdate` now and then to update the hook versions. Ruff and ty are updated with
`uv lock --upgrade-package ruff --upgrade-package ty` instead.

Keep tool configuration in `pyproject.toml` (not in separate config files) where the tool supports it.

## Code standards

### Type hints everywhere

- Every function, method, and class attribute has complete type annotations, including return types (`-> None` too).
- We support **Python 3.10+**. Use modern syntax that works on 3.10: `list[str]`, `str | None`, `type[T]`.
- Don't use newer-only syntax: no PEP 695 generics (`def f[T](...)`, `type X = ...`; use `TypeVar` instead), no
  `except*`. For typing features newer than 3.10 (`Self`, `override`, `TypeVar` defaults, etc.) import them from
  `typing_extensions`.
- [ty](https://docs.astral.sh/ty/) type-checks the whole project, and warnings count as errors. Don't silence errors
  with `# ty: ignore[...]` or `cast` without a comment explaining why it is necessary, and always name the rule
  being ignored.
- The package ships a `py.typed` marker so users get our types.
- Import `Shotgun` from `shotgun_api3.shotgun`, the module that defines it.

### Docstrings everywhere

Every module, class, function, and method gets a docstring, including private ones (a one-liner is fine for trivial
private helpers). We use **Google style**, rendered by Sphinx's `napoleon` extension.

- **Modules:** a short summary of what the module is for.
- **Public classes and functions:** a summary line, a longer explanation where useful, `Args:`, `Returns:`,
  `Raises:`, and an `Example:` section showing real usage.
- Don't repeat type information in docstrings. The annotations are the source of truth.

```python
@classmethod
def find_one(cls, sg: Shotgun, filters: Sequence[list[Any]] = ()) -> Self | None:
    """Find the first entity of this model's type that matches the given filters.

    Only the fields declared on the model are requested from Shotgun.

    Args:
        sg: The Shotgun connection to query.
        filters: Shotgun filters. All filters must match.

    Returns:
        The first matching entity, or ``None`` if nothing matches.

    Raises:
        SGModelError: If a linked entity can't be loaded.

    Example:
        >>> shot = Shot.find_one(sg, [["code", "is", "SH010"]])  # doctest: +SKIP
        >>> shot.code  # doctest: +SKIP
        'SH010'
    """
```

### Usage examples

- Every public API has at least one usage example, in its docstring and/or the narrative docs.
- Examples must be realistic (use real Shotgun entity types like `Shot`, `Asset`, `Task`, `Version`) and must actually
  work. Write them doctest-style (`>>>`): pytest runs every docstring in `src/` as a doctest. Mark lines that need a
  real Shotgun site with `# doctest: +SKIP`.

### Style

- Ruff handles linting and formatting. Don't hand-format around it.
- Descriptive names over abbreviations (`entity_type`, not `et`). Shotgun field names keep their Shotgun spelling
  (`sg_status_list`, `sg_cut_in`).
- Small, focused functions and modules. If a module grows past a few hundred lines, consider splitting it.
- No print statements in library code. Use the `logging` module with `logging.getLogger(__name__)`.
- Public exceptions live in one place (e.g. `sg_model.exceptions`) and share a common base class.

## Testing

**Write tests for everything.** New code without tests is not done. Bug fixes start with a failing test that
reproduces the bug.

- **Coverage must stay at or above 90%** (enforced by `pytest-cov` with `--cov-fail-under=90`). Aim higher for core
  modules. Don't game coverage with assertion-free tests.
- The suite must pass on every supported Python version (3.10 through the latest release). CI runs it on each one, and
  `.python-version` pins the minimum, 3.10, for local development, so code that needs a newer version fails early.
- Use `pytest`. Plain `assert` statements, fixtures in `conftest.py`, and `@pytest.mark.parametrize` for variations.
  No `unittest.TestCase` classes.
- Test names describe behavior: `test_find_one_returns_none_when_no_match`.

### Unit tests (`tests/unit/`)

- Fast, deterministic, no network or filesystem side effects.
- Test one unit of behavior at a time: model definition, field mapping, filter building, serialization to and from
  Shotgun dictionaries, error handling.
- Mock the Shotgun connection at the boundary (the `shotgun_api3.Shotgun` object), never our own internals.

### Integration tests (`tests/integration/`)

- Exercise full user workflows end to end: define models, connect, create, query, update, delete, follow entity links.
- Run against [fake-sg](https://github.com/austinwitherspoon/fake-sg), a local Shotgun server that the real
  `shotgun_api3` client talks to over HTTP. Use the `sg` fixture in `tests/integration/conftest.py`:
  each test gets its own fresh, empty site with Shotgun's standard schema. Don't use `mockgun`.
- Tests that need a real Shotgun site are marked `@pytest.mark.integration` and are skipped unless the `SG_URL`,
  `SG_SCRIPT_NAME`, and `SG_API_KEY` environment variables are set. Live tests must only touch a dedicated
  test project and must clean up everything they create. Never commit credentials.

## Documentation (`docs/`)

Documentation is built with **Sphinx**. CI builds it on every push and pull request to catch errors. It is
published to **GitHub Pages** only when a release is tagged (by `.github/workflows/release.yml`), and also on
**Read the Docs** (configured by `.readthedocs.yaml` at the repo root). Narrative pages are written in Markdown via MyST; the API reference is generated from docstrings with
`autodoc` and `napoleon`.

The docs should let a new developer go from zero to productive without reading the source:

- **Getting started:** installation, connecting, defining a first model, a first query.
- **User guide:** one page per topic (defining models, field types, filtering, entity links, creating/updating/
  deleting, error handling, testing with fake-sg).
- **API reference:** auto-generated for everything public.
- **Changelog.**

Whenever you add or change public behavior, update the relevant docs page and examples in the same change. The docs
build must pass with `-W` (warnings are errors).

Add noteworthy downstream-facing features, fixes, compatibility changes, and breaking changes to the Unreleased
section of `docs/changelog.md`. Skip internal-only changes and minor maintenance that does not affect users. Use
`### Added`, `### Changed`, `### Fixed`, or `### Removed` headings and clear, concise bullet points.

## Dependencies

- Keep runtime dependencies minimal: `pydantic` and `shotgun_api3` are the core. Justify anything else.
- Dev-only tools (pytest, pytest-cov, ruff, ty, sphinx, etc.) go in the dev dependency group.

## Workflow checklist

Before finishing a change:

- [ ] Public API is as simple as it can be, and consistent with existing patterns.
- [ ] Type hints and docstrings (with examples) on everything new or changed.
- [ ] Unit tests and, where it involves a user workflow, integration tests.
- [ ] Pre-commit hooks (ruff, ty, and the rest), `pytest` (coverage ≥ 90%), and the docs build all pass.
      Use pre-commit run --all-files
- [ ] Docs and README updated if user-facing behavior changed.
