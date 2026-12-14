# Querying

Every model has two class methods for reading data from Shotgun: {meth}`~sg_model.SGModel.find` and
{meth}`~sg_model.SGModel.find_one`. Both take a `shotgun_api3` connection as their first argument.

```python
from shotgun_api3 import Shotgun

sg = Shotgun("https://yourstudio.shotgrid.autodesk.com", script_name="my_tool", api_key="...")
```

## Filters

Filters use the normal Shotgun filter syntax. Anywhere Shotgun expects an entity dictionary, you can pass a model
object instead:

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

A field whose type is another model is automatically loaded as that model, along with all of its own declared fields:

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
entity is queried only once per `find` call, so if 100 shots share the same project, that project is loaded once and
every shot points to the exact same `Project` object.

Multi-entity fields work the same way using a `list`, and a field can link to several entity types using a union (`|`):

```python
class Version(SGModel):
    code: str
    entity: Shot | Asset | None = None
    playlists: list[Playlist] = []
```

### Circular links

Models can link back to each other in a loop—for example, a project's users whose `projects` list links back to that
same project. Use a string for a model that is defined further down in the file:

```python
class Project(SGModel):
    name: str
    users: list["HumanUser"] = []


class HumanUser(SGModel):
    login: str
    projects: list[Project] = []
```

Each entity in the loop is loaded once, and the resulting Python objects point back to each other:
`project.users[0].projects[0] is project`.

Equality (`==`) and dumping (`model_dump()`) work safely with circular links too. See {doc}`models` for details.

### Keeping the raw link

If you only want Shotgun's raw link dictionary—for example, to avoid loading a linked entity you do not need—type the
field as a `dict`. It is left exactly as Shotgun returned it:

```python
class Shot(SGModel):
    code: str
    project: dict[str, Any] | None = None


shot = Shot.find_one(sg, [["code", "is", "SH010"]])
print(shot.project)  # {"type": "Project", "id": 85, "name": "Big Buck Bunny"}
```

## Validation

All data is validated after every linked entity has been loaded. If the data returned by Shotgun does not match a
model's field types, `find` raises a `pydantic.ValidationError`. If a linked entity cannot be loaded (for example, it
was deleted or you do not have permission to view it), `find` raises {class}`~sg_model.SGModelError`.
