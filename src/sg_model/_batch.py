"""The :func:`batch` function, which saves many entities to Shotgun in a single request.

Example:
    >>> from sg_model import batch
    >>> batch(sg, create=[new_shot], update=[changed_shot], delete=[old_shot])  # doctest: +SKIP
"""

from collections.abc import Sequence
from typing import Any

from shotgun_api3.shotgun import Shotgun

from sg_model._loader import update_entities_from_shotgun
from sg_model.exceptions import SGModelError
from sg_model.model import SGModel


def batch(
    sg: Shotgun,
    *,
    create: Sequence[SGModel] = (),
    update: Sequence[SGModel] = (),
    delete: Sequence[SGModel] = (),
    revive: Sequence[SGModel] = (),
) -> None:
    """Create, update, delete, and revive many entities at once.

    Creates, updates, and deletes are sent to Shotgun in a single request, which succeeds or fails as a whole. Like
    :meth:`SGModel.update`, updates only send changed fields, and entities without changes are skipped.

    Afterwards, created entities have their ``id`` and any values Shotgun filled in, just like with
    :meth:`SGModel.create`.

    Shotgun can't revive entities in a batch, so revives are sent one at a time *before* the batch request, and are
    not undone if the batch fails. Reviving first means you can revive and update the same entity in one call.

    Everything is checked before anything is sent, so a mistake (like updating an entity that has no id) doesn't
    leave the work half done.

    Args:
        sg: The Shotgun connection to use.
        create: Entities to create.
        update: Entities to save changes to.
        delete: Entities to delete (retire). They keep their ids.
        revive: Deleted entities to bring back.

    Raises:
        SGModelError: If an entity to create already has an id, an entity to update, delete, or revive has no id,
            an entity links to an entity that hasn't been created yet, or an entity to delete is already deleted.

    Example:
        >>> shot = Shot.find_one(sg, [["code", "is", "SH010"]])  # doctest: +SKIP
        >>> shot.sg_status_list = "fin"  # doctest: +SKIP
        >>> new_shot = Shot(code="SH020", project=shot.project)  # doctest: +SKIP
        >>> batch(sg, create=[new_shot], update=[shot])  # doctest: +SKIP
        >>> new_shot.id  # doctest: +SKIP
        1235
    """
    # Build every request before sending anything, so mistakes are caught before any changes are made.
    create_requests = [_create_request(entity) for entity in create]
    entities_to_update: list[SGModel] = []
    update_requests: list[dict[str, Any]] = []
    for entity in update:
        update_request = _update_request(entity)
        if update_request is not None:
            entities_to_update.append(entity)
            update_requests.append(update_request)
    delete_requests = [_delete_request(entity) for entity in delete]
    for entity in revive:
        entity._require_id("revive")

    for entity in revive:
        entity.revive(sg)

    requests = create_requests + update_requests + delete_requests
    if not requests:
        return
    results = sg.batch(requests)

    # Shotgun returns one result per request, in the same order the requests were sent.
    saved_entities = [*create, *entities_to_update]
    saved_entity_results = results[: len(saved_entities)]
    update_entities_from_shotgun(sg, list(zip(saved_entities, saved_entity_results, strict=True)))

    delete_results = results[len(saved_entities) :]
    already_deleted = [entity for entity, was_deleted in zip(delete, delete_results, strict=True) if not was_deleted]
    if already_deleted:
        descriptions = ", ".join(f"{entity.__entity_type__} {entity.id}" for entity in already_deleted)
        raise SGModelError(f"Couldn't delete {descriptions} because they're already deleted.")


def _create_request(entity: SGModel) -> dict[str, Any]:
    """The batch request to create ``entity``."""
    return {
        "request_type": "create",
        "entity_type": entity.__entity_type__,
        "data": entity._data_for_create(),
        "return_fields": entity._shotgun_field_names(),
    }


def _update_request(entity: SGModel) -> dict[str, Any] | None:
    """The batch request to update ``entity``, or ``None`` if it has no changes to send."""
    entity_id = entity._require_id("update")
    data = entity._data_for_update()
    if not data:
        return None
    return {"request_type": "update", "entity_type": entity.__entity_type__, "entity_id": entity_id, "data": data}


def _delete_request(entity: SGModel) -> dict[str, Any]:
    """The batch request to delete ``entity``."""
    return {"request_type": "delete", "entity_type": entity.__entity_type__, "entity_id": entity._require_id("delete")}
