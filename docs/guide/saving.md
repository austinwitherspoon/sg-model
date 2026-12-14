# Creating, updating, and deleting

Models are saved with instance methods that take a `shotgun_api3` connection as their first argument.

For an `sg_utils.AsyncShotgun` connection, use `await shot.create_async(sg)`, `await shot.update_async(sg)`,
`await shot.delete_async(sg)`, and `await shot.revive_async(sg)` instead. They have the same behavior and validation.

## Create

```python
shot = Shot(code="SH010", project=project, sg_cut_in=1001)
shot.create(sg)
print(shot.id)  # assigned by Shotgun
```

Every field that isn't `None` is sent. Afterwards the model holds every value Shotgun returned, including its new
`id` and any values Shotgun filled in itself, such as a default `sg_status_list`.

Linked models are sent as links, so they must already exist in Shotgun. Linking to a model with no `id` raises
{class}`~sg_model.SGModelError`. Creating a model that already has an `id` raises too.

## Update

```python
shot.sg_status_list = "fin"
shot.update(sg)
```

By default, `update` only sends the fields that changed since the model was loaded or last saved, and does nothing if
nothing changed. That keeps you from overwriting other people's changes to fields you didn't touch.

A model you build yourself (rather than load with `find`) sends just the fields you passed in:

```python
Shot(id=1234, sg_status_list="fin").update(sg)  # only sends sg_status_list
```

To send every field on each update instead, set `update_changed_fields_only=False` on the model:

```python
class Shot(SGModel, update_changed_fields_only=False):
    code: str
    sg_status_list: str | None = None
```

## Delete and revive

```python
shot.delete(sg)  # moves the shot to Shotgun's trash
shot.revive(sg)  # brings it back
```

The model keeps its `id`, so you can revive what you deleted. Deleting an entity that is already deleted, or reviving
one that isn't, raises {class}`~sg_model.SGModelError`.

## Batch

{func}`~sg_model.batch` saves many entities in one request. If any request fails, Shotgun rolls back the whole batch:

```python
from sg_model import batch

new_shot = Shot(code="SH020", project=project)
old_shot.sg_status_list = "omt"

batch(sg, create=[new_shot], update=[old_shot], delete=[unused_shot])
print(new_shot.id)  # created models get their ids, just like with create()
```

With an async connection, use `await batch_async(sg, create=[new_shot], update=[old_shot])` after importing
`batch_async` from `sg_model`. It follows the same validation, ordering, and rollback rules.

Every model is checked before anything is sent, so a mistake (like an unsaved link) raises before Shotgun is changed.
Updates with nothing to send are skipped.

```{note}
Shotgun's batch can't revive entities, so models passed as `revive=` are revived one at a time before the rest of the
batch. They aren't rolled back if the batch fails.
```
