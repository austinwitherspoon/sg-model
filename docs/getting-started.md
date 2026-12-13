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

Create a {class}`~sg_model.Session` with your site URL and API script credentials:

```python
from sg_model import Session

session = Session(
    "https://yourstudio.shotgrid.autodesk.com",
    script_name="my_tool",
    api_key="...",
)
```

## Read some data

```python
data = session.connection.find_one(
    "Shot",
    [["code", "is", "SH010"]],
    ["code", "description", "sg_cut_in", "sg_cut_out"],
)
shot = Shot.model_validate(data)
print(shot.code, shot.sg_cut_in)
```

`Shot.model_validate` checks that the data from Shotgun matches the types you declared, and raises a clear
`pydantic.ValidationError` if it doesn't.

## Next steps

- {doc}`guide/models`: everything about defining models.
- {doc}`guide/sessions`: the ways to connect.
- {doc}`guide/testing`: test your code without a real Shotgun site.
