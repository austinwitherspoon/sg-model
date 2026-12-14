<img src="./docs/sg-model-social-preview.png" alt="sg-model social preview" width="100%">

[Documentation](https://austinwitherspoon.github.io/sg-model/) |
[Releases](https://github.com/austinwitherspoon/sg-model/releases) |
[PyPI](https://pypi.org/project/sg-model/)

If you find this project useful you may also be interested in these:

**[fake-sg](https://github.com/austinwitherspoon/fake-sg)**: A better mockgun. Shotgun emulator
with 100% API compatibility for better unit tests.

**[sg-utils](https://github.com/austinwitherspoon/sg-utils)**: Useful python utilities for shotgun
code. Async Shotgun client, caching, and more.

# sg-model

**Typed, Pydantic-powered models for Autodesk ShotGrid / Flow Production Tracking (Shotgun).**

`sg-model` does for Shotgun what [SQLModel](https://sqlmodel.tiangolo.com/) does for SQL databases: you define your
Shotgun entities as plain Python classes with type hints, and get validation, editor autocompletion, and a simple
ORM-style API for querying and editing data, all built on [Pydantic](https://docs.pydantic.dev/) and the official
[`shotgun_api3`](https://github.com/shotgunsoftware/python-api) client.

> **Status:** early development. The API below shows the intended design and may change before the first release.

## Why?

The raw `shotgun_api3` API works with untyped dictionaries and string field names:

```python
shots = sg.find(
    "Shot",
    [["project", "is", {"type": "Project", "id": 123}], ["sg_status_list", "is", "ip"]],
    ["code", "sg_status_list", "sg_cut_in", "sg_cut_out"],
)
print(shots[0]["sg_cut_in"])  # Typo in the key? You find out at runtime.
```

With `sg-model`, the same thing is typed, validated, and autocompletes in your editor:

```python
shots = Shot.find(sg, [["project", "is", project], ["sg_status_list", "is", "ip"]])
print(shots[0].sg_cut_in)  # int | None
print(shots[0].project.name)  # linked entities are loaded as models too
```

For SQLAlchemy-style expressions, annotate fields with `Mapped` and combine conditions with `&` and `|`:

```python
from sg_model import Mapped, SGModel


class Shot(SGModel):
    code: Mapped[str]


shots = Shot.find(sg, (Shot.code == "SH010") | (Shot.code == "SH020"))
```

Regular Shotgun filters remain available.

## Installation

```bash
pip install sg-model
# or
uv add sg-model
```

Requires Python 3.10+.

## Quick start

### 1. Define your entities

```python
from sg_model import SGModel


class Project(SGModel, entity_type="Project"):
    name: str


class Shot(SGModel, entity_type="Shot"):
    code: str
    description: str | None = None
    sg_status_list: str | None = None
    sg_cut_in: int | None = None
    sg_cut_out: int | None = None
    project: Project | None = None
```

Each class maps to a Shotgun entity type, and each annotated attribute maps to a field. Only the fields you declare
are requested from the server, so queries stay fast.

### 2. Connect

sg-model works with a normal `shotgun_api3` connection:

```python
from shotgun_api3 import Shotgun

sg = Shotgun("https://yourstudio.shotgrid.autodesk.com", script_name="my_tool", api_key="...")
```

### 3. Query, create, update, and delete

```python
from sg_model import batch

# Find a single entity
project = Project.find_one(sg, [["name", "is", "Big Buck Bunny"]])

# Find many, with filters. Models can be used anywhere Shotgun expects an entity.
shots = Shot.find(sg, [["project", "is", project], ["sg_status_list", "is", "ip"]])

for shot in shots:
    print(shot.code, shot.sg_cut_in, shot.sg_cut_out)

# Create
shot = Shot(code="SH010", project=project, sg_cut_in=1001, sg_cut_out=1050)
shot.create(sg)
print(shot.id)  # assigned by Shotgun

# Update (only the changed fields are sent)
shot.sg_status_list = "fin"
shot.update(sg)

# Delete, and bring it back
shot.delete(sg)
shot.revive(sg)

# Many changes in one request
batch(sg, create=[Shot(code="SH020", project=project)], update=[shot])
```

### Async use

The same operations are available with an `AsyncShotgun` connection from `sg-utils`:

```python
from sg_utils import AsyncShotgun
from sg_model import batch_async

async with AsyncShotgun("https://yourstudio.shotgrid.autodesk.com", script_name="my_tool", api_key="...") as sg:
    shots = await Shot.find_async(sg, [["sg_status_list", "is", "ip"]])
    shot = Shot(code="SH020", project=project)
    await shot.create_async(sg)
    shot.sg_status_list = "fin"
    await batch_async(sg, update=[shot])
```

`find_one_async`, `update_async`, `delete_async`, and `revive_async` mirror their synchronous counterparts too.

## Documentation

Full documentation, including a tutorial and API reference, lives in the [`docs/`](docs/) folder. It is published
to GitHub Pages with each release, and on Read the Docs.

## Development

This project uses [uv](https://docs.astral.sh/uv/).

```bash
uv sync                    # install the package and dev dependencies
uv run pytest              # run the test suite with coverage
uv run ruff check .        # lint
uv run ruff format .       # format
uv run ty check            # type check
```

Install the [pre-commit](https://pre-commit.com/) hooks once per clone. They run ruff, ty, and a few other checks on
every commit, the same as CI. The hooks need Python 3.11, separate from the project's Python 3.10 environment:

```bash
uv tool install --python 3.11 pre-commit
pre-commit install
```

See [AGENTS.md](AGENTS.md) for coding standards and contribution guidelines. They apply to human and AI contributors
alike.

Live integration tests use `SG_URL`, `SG_SCRIPT_NAME`, and `SG_API_KEY`, and run with
`uv run pytest -m integration --no-cov`. Use a dedicated test site, never production.

## Releasing

1. Check that the Unreleased section in `docs/changelog.md` describes the changes users need to know about.
2. Run the **Prepare release** workflow on `main` with a stable tag such as `v1.2.3`. Prereleases are not supported.
   The workflow runs CI, commits the versioned changelog, pushes the commit and tag atomically, and dispatches Release.
3. Release runs CI again on the tag, builds and publishes to PyPI, deploys the tagged docs, and attaches distributions
   to a GitHub release draft. Review the Copilot-written notes against the included changelog before publishing the
   draft. PyPI publication happens before that review.

The tag supplies the package version; do not bump `pyproject.toml` in a commit. Configure PyPI trusted publishing
for `release.yml` and the `pypi` environment, GitHub Pages to use Actions with the `github-pages` environment allowing
`v*` tags, and allow Actions to write contents and dispatch workflows. Branch protection must allow the release bot
to push the preparation commit. Copilot CLI requests use the repository owner's Copilot entitlement.

CI, documentation, and release logic are maintained in sg-utils and called from its `main` branch. Changes there take
effect in this repository automatically. PyPI publishing remains in this repository's release workflow because
trusted publishing does not support reusable workflows.

If preparation fails because `main` moved, rerun it from the latest `main`. If the commit and tag were pushed but
dispatch failed, manually run **Release** at that tag. Otherwise, rerun failed jobs in the existing Release run;
do not rerun a successful PyPI upload, as released versions are immutable. If a partial PyPI upload cannot be retried,
investigate the published files before choosing a new version. Existing release drafts are never overwritten.

## License

Licensed under the [Apache License, Version 2.0](LICENSE).
