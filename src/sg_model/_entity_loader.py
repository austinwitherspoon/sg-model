"""Hydrate raw Shotgun entity dictionaries into validated models, loading every linked entity along the way.

Hydration happens in three steps:

1. Each entity returned by Shotgun is turned into a model *without validation*, because its link fields still hold
   Shotgun link dictionaries like ``{"type": "Project", "id": 1}`` instead of ``Project`` model objects.
2. Every link whose entity type has a matching model class is collected and queried by ``id``, using one Shotgun
   request per model class. Any links on those newly loaded entities are collected in turn, level by level, until
   nothing is left to load. Each entity is loaded at most once per top-level call, so circular links (for example, a
   ``Project`` whose users link back to that same ``Project``) do not loop forever.
3. All Shotgun link dictionaries are replaced with the loaded model objects, and every model is validated in place.
"""

from __future__ import annotations

import inspect
from collections.abc import Collection, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Generic, TypeVar

from pydantic import AliasChoices
from pydantic_core import SchemaValidator
from sg_utils import AsyncShotgun
from shotgun_api3.shotgun import Shotgun

from sg_model._shotgun_links import (
    extract_shotgun_link_dicts,
    find_matching_model_class_for_link,
    is_shotgun_link_dict,
)
from sg_model.exceptions import SGModelError

if TYPE_CHECKING:
    from sg_model.model import SGModel

ModelType = TypeVar("ModelType", bound="SGModel")
ConnectionType = TypeVar("ConnectionType", Shotgun, AsyncShotgun)

# Pydantic 2.11+ added ``by_name`` / ``by_alias`` to ``SchemaValidator.validate_python``; older supported 2.x
# versions validate aliased fields only by their validation alias unless remapped.
_VALIDATE_PYTHON_SUPPORTS_BY_NAME = "by_name" in inspect.signature(SchemaValidator.validate_python).parameters


def _remap_field_names_for_legacy_pydantic(
    model_class: type[SGModel],
    field_values: dict[str, Any],
) -> dict[str, Any]:
    """Map Python field names to each field's validation alias for Pydantic versions without ``by_name``."""
    remapped: dict[str, Any] = {}
    for field_name, field_value in field_values.items():
        field_info = model_class.model_fields[field_name]
        alias = field_info.validation_alias if field_info.validation_alias is not None else field_info.alias
        if isinstance(alias, str):
            remapped[alias] = field_value
        elif isinstance(alias, AliasChoices):
            first_str_alias = next((choice for choice in alias.choices if isinstance(choice, str)), field_name)
            remapped[first_str_alias] = field_value
        else:
            remapped[field_name] = field_value
    return remapped


def _validate_model_in_place(model_instance: SGModel, field_values: dict[str, Any]) -> None:
    """Validate ``field_values`` (keyed by Python field name) into ``model_instance`` in place."""
    model_class = type(model_instance)
    if _VALIDATE_PYTHON_SUPPORTS_BY_NAME:
        model_class.__pydantic_validator__.validate_python(
            field_values,
            self_instance=model_instance,
            by_name=True,
            by_alias=False,
        )
    else:
        remapped_values = _remap_field_names_for_legacy_pydantic(model_class, field_values)
        model_class.__pydantic_validator__.validate_python(remapped_values, self_instance=model_instance)


class EntityLoader(Generic[ConnectionType]):
    """Hydrates models from raw Shotgun data, loads their linked entities, and validates everything at the end.

    Create one ``EntityLoader`` per top-level operation (such as a single ``find`` call), register raw Shotgun
    dictionaries with :meth:`add_raw_shotgun_entity`, and finish by calling
    :meth:`load_all_linked_entities_and_validate`.
    """

    def __init__(self, shotgun_connection: ConnectionType, caller_locals: dict[str, Any] | None = None) -> None:
        """Create a loader that uses ``shotgun_connection`` to query any linked entities."""
        self._shotgun_connection = shotgun_connection
        self._caller_locals = caller_locals
        self._loaded_entities_by_class_and_id: dict[tuple[type[SGModel], int], SGModel] = {}
        """Cache of every entity this loader already knows about, keyed by ``(model_class, entity_id)``."""
        self._raw_field_values_waiting_for_validation: dict[tuple[type[SGModel], int], dict[str, Any]] = {}
        """Raw field values from Shotgun waiting to have their links swapped in and be validated."""
        self._partial_update_fields_by_key: dict[tuple[type[SGModel], int], set[str]] = {}
        """Returned field names for partial-update responses, so unsent defaults are not snapshotted as known."""
        self._entity_ids_waiting_to_be_loaded: dict[type[SGModel], set[int]] = {}
        """Shotgun IDs of linked entities that still need to be queried, grouped by model class."""

    def remember_existing_entity_and_links(self, starting_entity: SGModel) -> None:
        """Register ``starting_entity`` and every model it links to so they are reused instead of re-queried.

        Used when creating or updating an entity, so its link fields keep pointing at the same Python model objects
        after Shotgun replies.
        """
        from sg_model.model import SGModel

        already_visited_object_ids: set[int] = set()
        entities_left_to_check = [starting_entity]

        while entities_left_to_check:
            current_entity = entities_left_to_check.pop()
            if id(current_entity) in already_visited_object_ids:
                continue
            already_visited_object_ids.add(id(current_entity))

            if current_entity.id is not None:
                for base_class in type(current_entity).__mro__:
                    if (
                        isinstance(base_class, type)
                        and issubclass(base_class, SGModel)
                        and base_class is not SGModel
                        and base_class.__entity_type__ == current_entity.__entity_type__
                    ):
                        self._loaded_entities_by_class_and_id.setdefault(
                            (base_class, current_entity.id),
                            current_entity,
                        )

            entities_left_to_check.extend(current_entity._get_currently_linked_models())

    def add_raw_shotgun_entity(
        self,
        model_class: type[ModelType],
        raw_entity_data: Mapping[str, Any],
        existing_model: ModelType | None = None,
        *,
        partial_update: bool = False,
    ) -> ModelType:
        """Turn one raw Shotgun dictionary into an unvalidated model and queue its links for loading.

        Args:
            model_class: The model class to build.
            raw_entity_data: The entity dictionary returned by Shotgun.
            existing_model: An existing model instance to update in place instead of creating a new one. Any fields
                not present in ``raw_entity_data`` keep their current values on ``existing_model``.
            partial_update: Whether ``raw_entity_data`` is a partial response (such as from ``sg.update``) that only
                confirms the returned fields rather than every declared field on the model.

        Returns:
            The model instance. Its link fields still hold raw Shotgun dictionaries until
            :meth:`load_all_linked_entities_and_validate` finishes.
        """
        declared_field_values = {
            field_name: raw_entity_data[field_name]
            for field_name in model_class.model_fields
            if field_name in raw_entity_data
        }

        if existing_model is None:
            model_instance = model_class.model_construct(**declared_field_values)
            merged_field_values = declared_field_values
        else:
            model_instance = existing_model
            existing_field_values = {
                field_name: getattr(existing_model, field_name) for field_name in model_class.model_fields
            }
            merged_field_values = {**existing_field_values, **declared_field_values}

        entity_cache_key = (model_class, raw_entity_data["id"])
        self._loaded_entities_by_class_and_id[entity_cache_key] = model_instance
        self._raw_field_values_waiting_for_validation[entity_cache_key] = merged_field_values
        if partial_update:
            self._partial_update_fields_by_key[entity_cache_key] = set(declared_field_values)
        self._queue_unloaded_links_from_field_values(model_class, merged_field_values)
        return model_instance

    def load_all_linked_entities_and_validate(self: EntityLoader[Shotgun]) -> None:
        """Load every queued linked entity level by level, then replace links and validate every model.

        Raises:
            SGModelError: If a linked entity cannot be found in Shotgun.
            pydantic.ValidationError: If any entity's data does not match its model's field types.
        """
        while self._entity_ids_waiting_to_be_loaded:
            # Take the current round of IDs to fetch, and reset the queue so links discovered during this round
            # are collected for the next round.
            pending_ids_for_this_round = self._entity_ids_waiting_to_be_loaded
            self._entity_ids_waiting_to_be_loaded = {}
            for model_class, entity_ids in pending_ids_for_this_round.items():
                self._fetch_missing_entities_from_shotgun(model_class, entity_ids)

        self._replace_links_and_validate_all_entities()

    async def load_all_linked_entities_and_validate_async(self: EntityLoader[AsyncShotgun]) -> None:
        """Asynchronously load queued links, then replace links and validate every model."""
        while self._entity_ids_waiting_to_be_loaded:
            pending_ids_for_this_round = self._entity_ids_waiting_to_be_loaded
            self._entity_ids_waiting_to_be_loaded = {}
            for model_class, entity_ids in pending_ids_for_this_round.items():
                unloaded_entity_ids = self._unloaded_entity_ids(model_class, entity_ids)
                if unloaded_entity_ids:
                    fetched = await self._shotgun_connection.find(
                        model_class.__entity_type__,
                        [["id", "in", unloaded_entity_ids]],
                        model_class._get_shotgun_field_names(),
                    )
                    self._add_fetched_entities(model_class, unloaded_entity_ids, fetched)
        self._replace_links_and_validate_all_entities()

    def _queue_unloaded_links_from_field_values(
        self,
        model_class: type[SGModel],
        raw_field_values: dict[str, Any],
    ) -> None:
        """Find every linked entity in ``raw_field_values`` that has not been loaded yet and add its ID to the queue."""
        linked_model_classes_by_field = model_class._get_linked_model_classes_by_field(self._caller_locals)
        for field_name, candidate_model_classes in linked_model_classes_by_field.items():
            for shotgun_link in extract_shotgun_link_dicts(raw_field_values.get(field_name)):
                linked_model_class = find_matching_model_class_for_link(shotgun_link, candidate_model_classes)
                if linked_model_class is None:
                    continue
                entity_cache_key = (linked_model_class, shotgun_link["id"])
                if entity_cache_key not in self._loaded_entities_by_class_and_id:
                    self._entity_ids_waiting_to_be_loaded.setdefault(linked_model_class, set()).add(shotgun_link["id"])

    def _fetch_missing_entities_from_shotgun(
        self: EntityLoader[Shotgun], model_class: type[SGModel], entity_ids: set[int]
    ) -> None:
        """Fetch all unloaded entities of ``model_class`` with the given IDs in a single Shotgun query."""
        # Skip any entity that was already loaded earlier in this same round by another query.
        unloaded_entity_ids = self._unloaded_entity_ids(model_class, entity_ids)
        if not unloaded_entity_ids:
            return

        fetched_raw_entities = self._shotgun_connection.find(
            model_class.__entity_type__,
            [["id", "in", unloaded_entity_ids]],
            model_class._get_shotgun_field_names(),
        )
        self._add_fetched_entities(model_class, unloaded_entity_ids, fetched_raw_entities)

    def _unloaded_entity_ids(self, model_class: type[SGModel], entity_ids: set[int]) -> list[int]:
        """Return IDs not already loaded, in a deterministic order."""
        return sorted(
            entity_id
            for entity_id in entity_ids
            if (model_class, entity_id) not in self._loaded_entities_by_class_and_id
        )

    def _add_fetched_entities(
        self,
        model_class: type[SGModel],
        unloaded_entity_ids: list[int],
        fetched_raw_entities: Sequence[Mapping[str, Any]],
    ) -> None:
        """Register fetched entities and report any IDs that were not returned."""
        for raw_entity_data in fetched_raw_entities:
            self.add_raw_shotgun_entity(model_class, raw_entity_data)

        missing_entity_ids = [
            entity_id
            for entity_id in unloaded_entity_ids
            if (model_class, entity_id) not in self._loaded_entities_by_class_and_id
        ]
        if missing_entity_ids:
            missing_entity_descriptions = ", ".join(
                f"{model_class.__entity_type__} {entity_id}" for entity_id in missing_entity_ids
            )
            raise SGModelError(
                f"Couldn't load the linked {missing_entity_descriptions}. It may have been deleted, or you may not "
                f"have permission to see it."
            )

    def _replace_links_and_validate_all_entities(self) -> None:
        """Swap raw Shotgun link dicts for loaded model instances, then validate every model in place."""
        resolved_field_values_by_key: dict[tuple[type[SGModel], int], dict[str, Any]] = {}

        # Phase 1: resolve every link dictionary across the whole graph before any validator runs so even circular
        # links never expose raw Shotgun link dictionaries to validators.
        for entity_cache_key, raw_field_values in self._raw_field_values_waiting_for_validation.items():
            model_instance = self._loaded_entities_by_class_and_id[entity_cache_key]
            linked_model_classes_by_field = type(model_instance)._get_linked_model_classes_by_field(self._caller_locals)

            field_values_with_models = {
                field_name: self._replace_shotgun_links_with_loaded_models(
                    field_value,
                    linked_model_classes_by_field.get(field_name, []),
                )
                for field_name, field_value in raw_field_values.items()
            }
            resolved_field_values_by_key[entity_cache_key] = field_values_with_models

            for field_name in linked_model_classes_by_field:
                if field_name in field_values_with_models:
                    object.__setattr__(model_instance, field_name, field_values_with_models[field_name])

        # Phase 2: validate linked entities before the entities that link to them so parent validators see fully
        # validated child models.
        validation_order = self._order_entities_for_validation(resolved_field_values_by_key)
        for entity_cache_key in validation_order:
            model_instance = self._loaded_entities_by_class_and_id[entity_cache_key]
            partial_fields = self._partial_update_fields_by_key.get(entity_cache_key)
            if partial_fields is not None:
                # ``validate_python(..., self_instance=...)`` resets PrivateAttrs and marks every validated key as set.
                # Preserve prior known-saved state, unset default baselines, and ``model_fields_set`` so unsent
                # defaults stay unknown and later in-place mutations are still detected.
                previous_saved_data = dict(model_instance._last_saved_shotgun_data)
                previous_initial_defaults = dict(model_instance._initial_default_field_values)
                previous_fields_set = set(model_instance.model_fields_set)
                _validate_model_in_place(model_instance, resolved_field_values_by_key[entity_cache_key])
                model_instance._last_saved_shotgun_data = previous_saved_data
                model_instance._initial_default_field_values = previous_initial_defaults
                model_instance.__pydantic_fields_set__ = previous_fields_set | partial_fields
            else:
                # Validate into ``self_instance`` so every other model that links to this object keeps pointing at the
                # exact same Python instance.
                _validate_model_in_place(model_instance, resolved_field_values_by_key[entity_cache_key])

        for entity_cache_key in validation_order:
            known_fields = self._partial_update_fields_by_key.get(entity_cache_key)
            self._loaded_entities_by_class_and_id[entity_cache_key]._remember_saved_state(field_names=known_fields)

        self._raw_field_values_waiting_for_validation.clear()
        self._partial_update_fields_by_key.clear()

    def _order_entities_for_validation(
        self,
        resolved_field_values_by_key: dict[tuple[type[SGModel], int], dict[str, Any]],
    ) -> list[tuple[type[SGModel], int]]:
        """Return pending entity keys in post-order so dependencies are validated before dependents."""
        ordered_keys: list[tuple[type[SGModel], int]] = []
        visited_keys: set[tuple[type[SGModel], int]] = set()
        key_by_object_id = {id(self._loaded_entities_by_class_and_id[key]): key for key in resolved_field_values_by_key}

        def visit(entity_key: tuple[type[SGModel], int]) -> None:
            if entity_key in visited_keys:
                return
            visited_keys.add(entity_key)
            for field_value in resolved_field_values_by_key[entity_key].values():
                candidate_items = field_value if isinstance(field_value, list) else [field_value]
                for item in candidate_items:
                    dependency_key = key_by_object_id.get(id(item))
                    if dependency_key is not None:
                        visit(dependency_key)
            ordered_keys.append(entity_key)

        for entity_key in resolved_field_values_by_key:
            visit(entity_key)
        return ordered_keys

    def _replace_shotgun_links_with_loaded_models(
        self,
        field_value: Any,
        candidate_model_classes: list[type[SGModel]],
    ) -> Any:
        """Replace Shotgun link dictionaries in ``field_value`` (whether a single link or a list) with loaded models."""
        if isinstance(field_value, list):
            return [
                self._replace_shotgun_links_with_loaded_models(list_item, candidate_model_classes)
                for list_item in field_value
            ]

        if not is_shotgun_link_dict(field_value):
            return field_value

        linked_model_class = find_matching_model_class_for_link(field_value, candidate_model_classes)
        if linked_model_class is None:
            return field_value

        return self._loaded_entities_by_class_and_id[(linked_model_class, field_value["id"])]


def apply_shotgun_results_to_models(
    shotgun_connection: Shotgun,
    models_and_shotgun_results: Sequence[tuple[SGModel, Mapping[str, Any]]],
    *,
    partial_models: Collection[SGModel] = (),
) -> None:
    """Update models in place with the entity data Shotgun returned after creating or updating them.

    Any link in Shotgun's reply that points to a model already linked from these entities reuses that existing Python
    object. Any newly returned linked entities (such as ``created_by``) are loaded from Shotgun.

    Args:
        shotgun_connection: The Shotgun connection used to load any new linked entities.
        models_and_shotgun_results: Pairs of ``(model, raw_shotgun_data)`` for each saved entity.
        partial_models: Models whose Shotgun reply only contains updated fields rather than all declared fields.
    """
    entity_loader = _prepare_shotgun_results(shotgun_connection, models_and_shotgun_results, partial_models)
    entity_loader.load_all_linked_entities_and_validate()


async def apply_shotgun_results_to_models_async(
    shotgun_connection: AsyncShotgun,
    models_and_shotgun_results: Sequence[tuple[SGModel, Mapping[str, Any]]],
    *,
    partial_models: Collection[SGModel] = (),
) -> None:
    """Asynchronously update models with Shotgun results and hydrate any new links."""
    entity_loader = _prepare_shotgun_results(shotgun_connection, models_and_shotgun_results, partial_models)
    await entity_loader.load_all_linked_entities_and_validate_async()


def _prepare_shotgun_results(
    shotgun_connection: ConnectionType,
    models_and_shotgun_results: Sequence[tuple[SGModel, Mapping[str, Any]]],
    partial_models: Collection[SGModel],
) -> EntityLoader[ConnectionType]:
    """Register saved models and results for subsequent synchronous or asynchronous hydration."""
    # Retain every newly assigned Shotgun ID up front so that if loading a linked entity or validating the response
    # fails, the already-committed models do not remain with ``id=None`` and risk duplicate creation on retry.
    for model_instance, raw_entity_data in models_and_shotgun_results:
        if model_instance.id is None and "id" in raw_entity_data:
            object.__setattr__(model_instance, "id", raw_entity_data["id"])
            model_instance.model_fields_set.add("id")

    partial_model_ids = {id(model) for model in partial_models}
    entity_loader = EntityLoader(shotgun_connection)
    for model_instance, _ in models_and_shotgun_results:
        entity_loader.remember_existing_entity_and_links(model_instance)
    for model_instance, raw_entity_data in models_and_shotgun_results:
        entity_loader.add_raw_shotgun_entity(
            type(model_instance),
            raw_entity_data,
            existing_model=model_instance,
            partial_update=id(model_instance) in partial_model_ids,
        )
    return entity_loader
