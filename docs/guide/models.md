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

## Entity links

A field typed as another model is an entity link. Use a list for multi-entity fields, a union for links that can
point at several entity types, and a string for a model defined further down (which also allows models that link to
each other):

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

See {doc}`querying` for how links are loaded, and how to keep a link as a plain dict instead.

## Equality

`==` compares a model's own field values, including its `id`. Linked models are compared only by their Shotgun
entity type and `id`, not by their field data. This also applies to links inside lists and dicts, so cyclic links
do not cause recursive comparisons.

```python
class Shot(SGModel):
    code: str
    project: Project


first = Shot(id=1, code="SH010", project=Project(id=2, name="Original name"))
second = Shot(id=1, code="SH010", project=Project(id=2, name="Updated name"))
assert first == second  # the same shot values and the same project link
assert first.project != second.project  # comparing the projects themselves checks their names
```

Models of different Python classes are not equal when compared directly. Within a link, different model classes
that represent the same Shotgun entity type and `id` are considered the same link. Saved-state tracking does not
affect equality. Unsaved links compare by entity type and their `None` id.

## Serialization

`model_dump()` dumps the model's own fields normally, but replaces every linked model with a Shotgun-style link
dict. No `SGModel` instances remain in the output, even inside lists and dicts or when links are cyclic:

```python
shot = Shot(id=1, code="SH010", project=Project(id=2, name="Big Buck Bunny"))
data = shot.model_dump()
assert data["project"] == {"type": "Project", "id": 2, "name": "Big Buck Bunny"}
```

A link's `name` is the first non-`None` value among its `name`, `code`, and `content` attributes, in that order.
If none is available, the `name` key is omitted. Unsaved links have `"id": None`. Raw link dicts stay unchanged.

`model_dump(mode="json")` and `model_dump_json()` use the same shallow links. Pydantic field serializers and dump
options such as `by_alias`, `exclude_unset`, and `include`/`exclude` still apply. A link dict is not a full model
dump, so it may not contain enough fields to reconstruct the linked model with `model_validate()`.

## Extending a model

A subclass keeps its parent's entity type, so you can add studio-specific fields to a shared model:

```python
class StudioShot(Shot):
    sg_vendor: str | None = None


assert StudioShot.__entity_type__ == "Shot"
```
