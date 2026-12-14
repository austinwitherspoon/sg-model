# Querying

Every model has two class methods for reading data: {meth}`~sg_model.SGModel.find` and
{meth}`~sg_model.SGModel.find_one`. Both take a `shotgun_api3` connection as their first argument.

```python
from shotgun_api3 import Shotgun

sg = Shotgun("https://yourstudio.shotgrid.autodesk.com", script_name="my_tool", api_key="...")
```

## Filters

Filters use the normal Shotgun filter syntax. Wherever Shotgun expects an entity, you can pass a model instead:

```python
project = Project.find_one(sg, [["name", "is", "Big Buck Bunny"]])

shots = Shot.find(
    sg,
    [["project", "is", project], ["sg_status_list", "is", "ip"]],
    order=[{"field_name": "code", "direction": "asc"}],
    limit=10,
)
```

`find_one` returns `None` when nothing matches. Only the fields declared on the model are requested from Shotgun.

## Linked entities

A field whose type is another model is loaded as that model, with all of its own declared fields:

```python
class Project(SGModel):
    name: str


class Shot(SGModel):
    code: str
    project: Project | None = None


shot = Shot.find_one(sg, [["code", "is", "SH010"]])
print(shot.project.name)  # "Big Buck Bunny"
```

Links are followed as deep as your models go: if `Project` links to other models, those are loaded too. Each linked
entity is queried only once per `find` call, so if 100 shots share a project, the project is loaded once and every
shot points at the same `Project` object.

Multi-entity fields work the same way with a list, and a field can link to several entity types with a union:

```python
class Version(SGModel):
    code: str
    entity: Shot | Asset | None = None
    playlists: list[Playlist] = []
```

### Cyclic links

Models can link to each other in a loop, for example a project's users whose projects link back to the project. Use
a string for a model that is defined further down:

```python
class Project(SGModel):
    name: str
    users: list["HumanUser"] = []


class HumanUser(SGModel):
    login: str
    projects: list[Project] = []
```

The loop is loaded once, and the objects point back at each other: `project.users[0].projects[0] is project`.

Equality and serialization work with cyclic links too. See {doc}`models` for how linked entities are compared
and dumped.

### Keeping the raw link

If you only want Shotgun's link dict, for example to avoid loading an entity you don't need, type the field as a
`dict`. It's left exactly as Shotgun returned it:

```python
class Shot(SGModel):
    code: str
    project: dict[str, Any] | None = None


shot = Shot.find_one(sg, [["code", "is", "SH010"]])
print(shot.project)  # {"type": "Project", "id": 85, "name": "Big Buck Bunny"}
```

## Validation

All data is validated after every linked entity is loaded. If the data from Shotgun doesn't match a model's field
types, `find` raises a `pydantic.ValidationError`. If a linked entity can't be loaded (for example, it was deleted),
it raises {class}`~sg_model.SGModelError`.
