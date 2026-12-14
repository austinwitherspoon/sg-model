# Defining models

Every Shotgun entity type you work with gets a model: a subclass of {class}`~sg_model.SGModel`. Models are
[Pydantic models](https://docs.pydantic.dev/latest/concepts/models/), so everything you know about Pydantic applies.

## Entity types

Pass the Shotgun entity type name as the `entity_type` class argument:

```python
from sg_model import SGModel


class Character(SGModel, entity_type="CustomEntity01"):
    code: str
```

If you leave `entity_type` out, the Python class name is used, so `class Shot(SGModel)` maps to `"Shot"`.

## Fields

Each typed attribute on your class is a Shotgun field, using its Shotgun field name:

```python
class Shot(SGModel, entity_type="Shot"):
    code: str
    description: str | None = None
    sg_status_list: str | None = None
    sg_cut_in: int | None = None
```

Every model also has an `id` field. It starts as `None` until the entity exists in Shotgun.

Field values are checked both when you create a model and whenever you assign a new value to a field:

```python
shot = Shot(code="SH010")
shot.sg_cut_in = "soon"  # raises pydantic.ValidationError
```

## Entity links

A field whose type is another model is an entity link. Use a `list` for multi-entity fields, a union (`|`) for links
that can point to more than one entity type, and a string name (`"HumanUser"`) for a model defined further down in
the file (which also lets two models link to each other):

```python
class Project(SGModel):
    name: str
    users: list["HumanUser"] = []


class HumanUser(SGModel):
    login: str
    projects: list[Project] = []


class Version(SGModel):
    code: str
    project: Project | None = None
    entity: Shot | Asset | None = None
```

See {doc}`querying` for how linked entities are loaded, and how to keep a link as a plain dictionary instead.

## Equality

`==` compares all of a model's own field values, including its `id`. Linked models are compared only by their Shotgun
entity type and `id`, not by their own fields. This also applies to links inside lists and dictionaries, so circular
links (where two models link back to each other) do not cause infinite loops.

```python
class Shot(SGModel):
    code: str
    project: Project


first_shot = Shot(id=1, code="SH010", project=Project(id=2, name="Original name"))
second_shot = Shot(id=1, code="SH010", project=Project(id=2, name="Updated name"))
assert first_shot == second_shot  # same shot fields and same project link (type and id)
assert first_shot.project != second_shot.project  # comparing the projects directly checks their names
```

Models of different Python classes are never equal when compared directly. Inside a link field, two different model
classes that represent the same Shotgun entity type and `id` are treated as the same link. Whether a model has been
saved or loaded from Shotgun does not affect equality. Unsaved links are compared by their entity type and their
`None` id.

## Converting models to dictionaries and JSON

`model_dump()` converts a model's own fields into a dictionary as usual, and replaces every linked model with a short
Shotgun-style link dictionary. No `SGModel` instances remain in the output, even inside lists and dictionaries or when
links are circular:

```python
shot = Shot(id=1, code="SH010", project=Project(id=2, name="Big Buck Bunny"))
dumped_shot = shot.model_dump()
assert dumped_shot["project"] == {"type": "Project", "id": 2, "name": "Big Buck Bunny"}
```

A link dictionary's `"name"` is taken from the first non-`None` value among the linked model's `name`, `code`, and
`content` fields, in that order. If none of those fields has a value, the `"name"` key is left out. Unsaved links have
`"id": None`. Raw Shotgun link dictionaries are kept as-is.

`model_dump(mode="json")` and `model_dump_json()` use the same short link dictionaries. Standard Pydantic field
serializers and dump options such as `by_alias`, `exclude_unset`, `include`, and `exclude` continue to work normally.
Because a short link dictionary does not contain all of a linked model's fields, it may not be enough on its own to
rebuild the linked model with `model_validate()`.

## Extending a model

A subclass inherits its parent's `entity_type`, so you can easily add studio-specific fields to a shared base model:

```python
class StudioShot(Shot):
    sg_vendor: str | None = None


assert StudioShot.__entity_type__ == "Shot"
```
