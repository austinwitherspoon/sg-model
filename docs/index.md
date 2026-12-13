# sg-model

**Typed, Pydantic-powered models for Autodesk ShotGrid / Flow Production Tracking (Shotgun).**

`sg-model` does for Shotgun what [SQLModel](https://sqlmodel.tiangolo.com/) does for SQL databases. You define your
Shotgun entities as plain Python classes with type hints, and get validation, editor autocompletion, and a simple API
for working with your data. It's built on [Pydantic](https://docs.pydantic.dev/) and the official
[`shotgun_api3`](https://github.com/shotgunsoftware/python-api) client.

```python
from sg_model import SGModel


class Shot(SGModel, entity_type="Shot"):
    code: str
    sg_status_list: str | None = None
    sg_cut_in: int | None = None
    sg_cut_out: int | None = None
```

:::{note}
sg-model is in early development. Querying, creating, updating, and deleting entities through a
{class}`~sg_model.Session` are being built now. Until then, {attr}`Session.connection <sg_model.Session.connection>`
gives you the underlying `shotgun_api3` connection.
:::

```{toctree}
:maxdepth: 2
:caption: Contents

getting-started
guide/index
api
changelog
```
