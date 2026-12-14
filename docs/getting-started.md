# Getting started

## Installation

sg-model needs Python 3.10 or newer.

```bash
pip install sg-model
```

or, with [uv](https://docs.astral.sh/uv/):

```bash
uv add sg-model
```

## Define a model

A model is a class that describes one Shotgun entity type and the fields you want to work with:

```python
from sg_model import SGModel


class Shot(SGModel, entity_type="Shot"):
    code: str
    description: str | None = None
    sg_cut_in: int | None = None
    sg_cut_out: int | None = None
```

Field names are the Shotgun field names (`sg_cut_in`, not "Cut In"). Fields that can be empty in Shotgun should be
optional (`int | None = None`).

## Connect to Shotgun

sg-model uses the official `shotgun_api3` client. Create a connection with your site URL and API script credentials:

```python
from shotgun_api3 import Shotgun

sg = Shotgun("https://yourstudio.shotgrid.autodesk.com", script_name="my_tool", api_key="...")
```

## Read some data

```python
shot = Shot.find_one(sg, [["code", "is", "SH010"]])
print(shot.code, shot.sg_cut_in)
```

Only the fields declared on `Shot` are requested, and the data is checked against the types you declared. A
`pydantic.ValidationError` is raised if it doesn't match.

## Make changes

```python
shot.sg_cut_out = 1100
shot.update(sg)  # sends only the changed field
```

## Next steps

- {doc}`guide/models`: everything about defining models.
- {doc}`guide/querying`: filters and linked entities.
- {doc}`guide/saving`: creating, updating, deleting, and batches.
- {doc}`guide/testing`: test your code without a real Shotgun site.
