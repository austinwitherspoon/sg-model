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

## Async queries

Use an `AsyncShotgun` connection from `sg-utils` and await {meth}`~sg_model.SGModel.find_async` or
{meth}`~sg_model.SGModel.find_one_async`. Filters, ordering, limits, and linked entity loading work the same way:

```python
from sg_utils import AsyncShotgun

async with AsyncShotgun("https://yourstudio.shotgrid.autodesk.com", script_name="my_tool", api_key="...") as sg:
    shots = await Shot.find_async(sg, [["sg_status_list", "is", "ip"]], limit=10)
    shot = await Shot.find_one_async(sg, [["code", "is", "SH010"]])
```

### Expression filters

For SQLAlchemy-style filtering, annotate queryable fields with {class}`~sg_model.Mapped`. Instance attributes retain
their normal Python types and Pydantic validation. Use {func}`~sg_model.mapped_field` for defaults:

```python
from sg_model import Mapped, SGModel, mapped_field


class Shot(SGModel):
    code: Mapped[str]
    sg_cut_in: Mapped[int | None] = mapped_field(default=None)


shots = Shot.find(
    sg,
    ((Shot.code == "SH010") | (Shot.code == "SH020")) & (Shot.sg_cut_in >= 1001),
)
```

Use `&` for AND and `|` for OR, with parentheses around comparisons. Python's `and` and `or` cannot build filter
expressions and raise an error instead. Expressions can also be mixed with normal filters:

```python
shots = Shot.find(sg, [["sg_status_list", "is", "ip"], Shot.code.starts_with("SH")])
```

Expressions support `==`, `!=`, `<`, `>`, `<=`, and `>=`. The inclusive comparisons become a group containing an
equality and a strict comparison. `in_` and `not_in` take a sequence of values, for example
`Shot.code.in_(["SH010", "SH020"])`.

All other [Shotgun filter relations](https://developers.shotgridsoftware.com/python-api/reference.html#operators-and-arguments)
are available as methods with the same names, such as `between`, `not_contains`, `in_last`, `in_calendar_week`,
`type_is`, and `name_contains`:

```python
from sg_model import FilterField

recent = FilterField("created_at").in_last(2, "WEEK")
shot_links = FilterField("entity").type_is("Shot")
outside_range = Shot.sg_cut_in.not_between(1001, 1100)
```

For other or future relations, `op` accepts a relation name and its arguments in the same order as Shotgun. Shotgun
decides which relations are valid for each field type. For dot-notation paths or
fields that are not declared on your model, use {class}`~sg_model.FilterField`, for example
`FilterField("sg_task.Task.step.Step.id") == 2`.

`Mapped` is opt-in: existing plain annotations and raw Shotgun filters continue to work. At runtime, plain annotated
fields can also be used as expressions, but type checkers understand class-level expressions only with `Mapped`.
`mapped_field` accepts Pydantic `Field` options such as `default_factory` and `alias`.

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
