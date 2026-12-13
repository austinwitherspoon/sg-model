# Defining models

Every Shotgun entity type you work with gets a model: a subclass of {class}`~sg_model.SGModel`. Models are
[Pydantic models](https://docs.pydantic.dev/latest/concepts/models/), so everything you know about Pydantic applies.

## Entity types

Pass the Shotgun entity type as the `entity_type` class argument:

```python
from sg_model import SGModel


class Character(SGModel, entity_type="CustomEntity01"):
    code: str
```

If you leave `entity_type` out, the class name is used, so `class Shot(SGModel)` maps to `Shot`.

## Fields

Each annotated attribute is a Shotgun field, using the Shotgun field name:

```python
class Shot(SGModel, entity_type="Shot"):
    code: str
    description: str | None = None
    sg_status_list: str | None = None
    sg_cut_in: int | None = None
```

Every model also has an `id` field. It's `None` until the entity exists in Shotgun.

Values are validated when you create a model and when you assign to a field:

```python
shot = Shot(code="SH010")
shot.sg_cut_in = "soon"  # raises pydantic.ValidationError
```

## Extending a model

A subclass keeps its parent's entity type, so you can add studio-specific fields to a shared model:

```python
class StudioShot(Shot):
    sg_vendor: str | None = None


assert StudioShot.__entity_type__ == "Shot"
```
