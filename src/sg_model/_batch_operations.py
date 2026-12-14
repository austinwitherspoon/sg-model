"""The :func:`batch` function, which saves many entities to Shotgun in a single request.

Example:
    >>> from sg_model import batch
    >>> batch(sg, create=[new_shot], update=[changed_shot], delete=[old_shot])  # doctest: +SKIP
"""

from collections.abc import Sequence
from typing import Any

from shotgun_api3.shotgun import Shotgun

from sg_model._entity_loader import apply_shotgun_results_to_models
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

    Creates, updates, and deletes are sent to Shotgun in a single batch request, which either succeeds or fails as a
    whole. Just like :meth:`SGModel.update`, updates only send changed fields, and entities without changes are
    skipped.

    After the batch finishes, created models hold their new ``id`` and any values Shotgun filled in automatically,
    just like with :meth:`SGModel.create`.

    Shotgun does not support reviving entities inside a batch request, so revives are sent one at a time *before*
    the batch request, and are not undone if the batch later fails. Reviving first lets you revive and update the
    same entity in one ``batch()`` call.

    Every entity is checked before anything is sent to Shotgun, so a mistake (like updating an entity that has no
    ``id``) fails early without leaving the work half done.

    Args:
        sg: The Shotgun connection to use.
        create: Models to create in Shotgun.
        update: Models with changes to save to Shotgun.
        delete: Models to delete (move to trash) in Shotgun. They keep their ``id`` values.
        revive: Deleted models to restore in Shotgun.

    Raises:
        SGModelError: If a model to create already has an ``id``, a model to update, delete, or revive has no ``id``,
            a model links to another model that has not been created yet, or a model to delete is already deleted.

    Example:
        >>> shot = Shot.find_one(sg, [["code", "is", "SH010"]])  # doctest: +SKIP
        >>> shot.sg_status_list = "fin"  # doctest: +SKIP
        >>> new_shot = Shot(code="SH020", project=shot.project)  # doctest: +SKIP
        >>> batch(sg, create=[new_shot], update=[shot])  # doctest: +SKIP
        >>> new_shot.id  # doctest: +SKIP
        1235
    """
    # Build and validate every request up front so mistakes are caught before any changes are sent to Shotgun.
    create_batch_requests = [_build_create_batch_request(entity) for entity in create]

    models_with_changes_to_update: list[SGModel] = []
    update_batch_requests: list[dict[str, Any]] = []
    for entity in update:
        update_request = _build_update_batch_request(entity)
        if update_request is not None:
            models_with_changes_to_update.append(entity)
            update_batch_requests.append(update_request)

    delete_batch_requests = [_build_delete_batch_request(entity) for entity in delete]

    for entity in revive:
        entity._get_required_id("revive")

    # Revive entities first (one at a time, since Shotgun's batch API does not support revive).
    for entity in revive:
        entity.revive(sg)

    all_batch_requests = create_batch_requests + update_batch_requests + delete_batch_requests
    if not all_batch_requests:
        return

    batch_results = sg.batch(all_batch_requests)

    # Shotgun returns one result per request, in the exact order the requests were sent.
    created_and_updated_models = [*create, *models_with_changes_to_update]
    created_and_updated_results = batch_results[: len(created_and_updated_models)]
    apply_shotgun_results_to_models(
        sg,
        list(zip(created_and_updated_models, created_and_updated_results, strict=True)),
        partial_models=models_with_changes_to_update,
    )

    delete_batch_results = batch_results[len(created_and_updated_models) :]
    already_deleted_models = [
        entity for entity, was_deleted in zip(delete, delete_batch_results, strict=True) if not was_deleted
    ]
    if already_deleted_models:
        already_deleted_descriptions = ", ".join(
            f"{entity.__entity_type__} {entity.id}" for entity in already_deleted_models
        )
        raise SGModelError(f"Couldn't delete {already_deleted_descriptions} because they're already deleted.")


def _build_create_batch_request(entity: SGModel) -> dict[str, Any]:
    """Build the Shotgun batch request dictionary for creating ``entity``."""
    return {
        "request_type": "create",
        "entity_type": entity.__entity_type__,
        "data": entity._build_data_for_create(),
        "return_fields": entity._get_shotgun_field_names(),
    }


def _build_update_batch_request(entity: SGModel) -> dict[str, Any] | None:
    """Build the Shotgun batch request dictionary for updating ``entity``, or return ``None`` if nothing changed."""
    entity_id = entity._get_required_id("update")
    fields_to_update = entity._build_data_for_update()
    if not fields_to_update:
        return None
    return {
        "request_type": "update",
        "entity_type": entity.__entity_type__,
        "entity_id": entity_id,
        "data": fields_to_update,
    }


def _build_delete_batch_request(entity: SGModel) -> dict[str, Any]:
    """Build the Shotgun batch request dictionary for deleting ``entity``."""
    return {
        "request_type": "delete",
        "entity_type": entity.__entity_type__,
        "entity_id": entity._get_required_id("delete"),
    }
