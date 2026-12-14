"""Turn raw Shotgun entity data into validated models, loading every linked entity along the way.

Loading happens in three steps:

1. Each entity from Shotgun becomes a model *without validation*, because its link fields still hold Shotgun link
   dicts like ``{"type": "Project", "id": 1}`` instead of ``Project`` models.
2. Every link to an entity type that has a model is collected, and those entities are queried by id, with one query
   per model. Their links are collected in turn, level by level, until nothing is left to load. Each entity is loaded
   only once per top-level call, so cyclic links (a Project's users link back to the Project) don't loop forever.
3. The link dicts are swapped for the loaded models, and every model is validated.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, TypeVar

from shotgun_api3.shotgun import Shotgun

from sg_model.exceptions import SGModelError

if TYPE_CHECKING:
    from sg_model.model import SGModel

ModelT = TypeVar("ModelT", bound="SGModel")


class EntityLoader:
    """Builds models from Shotgun data, loading linked entities and validating everything at the end.

    Create one loader per top-level call (such as one ``find``), add Shotgun data with :meth:`add_shotgun_data`,
    then call :meth:`load_linked_entities`.
    """

    def __init__(self, sg: Shotgun) -> None:
        """Create a loader that queries ``sg`` for linked entities."""
        self._sg = sg
        self._entities_by_model_and_id: dict[tuple[type[SGModel], int], SGModel] = {}
        """Every entity this loader knows about, so each linked entity is only loaded once."""
        self._unvalidated_values: dict[tuple[type[SGModel], int], dict[str, Any]] = {}
        """Field values from Shotgun waiting to be validated, for each entity this loader built or updated."""
        self._ids_to_load_by_model: dict[type[SGModel], set[int]] = {}
        """Ids of linked entities that still need to be loaded, grouped by model."""

    def remember_existing_entity(self, entity: SGModel) -> None:
        """Reuse ``entity``, and every model it links to, instead of loading them from Shotgun again.

        Used when saving an entity, so its links keep pointing at the same model objects afterwards.
        """
        visited_object_ids: set[int] = set()
        entities_to_visit = [entity]
        while entities_to_visit:
            current_entity = entities_to_visit.pop()
            if id(current_entity) in visited_object_ids:
                continue
            visited_object_ids.add(id(current_entity))
            if current_entity.id is not None:
                self._entities_by_model_and_id.setdefault((type(current_entity), current_entity.id), current_entity)
            entities_to_visit.extend(current_entity._linked_models())

    def add_shotgun_data(
        self, model_class: type[ModelT], shotgun_data: Mapping[str, Any], into: ModelT | None = None
    ) -> ModelT:
        """Turn one entity's Shotgun data into a model, without validating it yet.

        Args:
            model_class: The model to build.
            shotgun_data: The entity as returned by Shotgun.
            into: An existing model to update with ``shotgun_data``, instead of building a new one. Its fields that
                aren't in ``shotgun_data`` keep their current values.

        Returns:
            The model. Its link fields aren't filled in until :meth:`load_linked_entities` is called.
        """
        values = {
            field_name: shotgun_data[field_name]
            for field_name in model_class.model_fields
            if field_name in shotgun_data
        }
        if into is None:
            entity = model_class.model_construct(**values)
        else:
            entity = into
            current_values = {field_name: getattr(into, field_name) for field_name in model_class.model_fields}
            values = {**current_values, **values}

        key = (model_class, shotgun_data["id"])
        self._entities_by_model_and_id[key] = entity
        self._unvalidated_values[key] = values
        self._queue_links_to_load(model_class, values)
        return entity

    def load_linked_entities(self) -> None:
        """Load every linked entity, level by level, then validate every entity this loader built.

        Raises:
            SGModelError: If a linked entity can't be found.
            pydantic.ValidationError: If any entity doesn't match its model.
        """
        while self._ids_to_load_by_model:
            ids_to_load_by_model = self._ids_to_load_by_model
            self._ids_to_load_by_model = {}
            for model_class, entity_ids in ids_to_load_by_model.items():
                self._load_entities_by_id(model_class, entity_ids)
        self._validate_all_entities()

    def _queue_links_to_load(self, model_class: type[SGModel], values: dict[str, Any]) -> None:
        """Note every entity linked from ``values`` that hasn't been loaded yet."""
        for field_name, linked_model_classes in model_class._linked_model_classes_by_field().items():
            for link in _shotgun_links_in(values.get(field_name)):
                linked_model_class = _model_class_for_link(link, linked_model_classes)
                if linked_model_class is None:
                    continue
                if (linked_model_class, link["id"]) not in self._entities_by_model_and_id:
                    self._ids_to_load_by_model.setdefault(linked_model_class, set()).add(link["id"])

    def _load_entities_by_id(self, model_class: type[SGModel], entity_ids: set[int]) -> None:
        """Query Shotgun for the entities with these ids, in a single request."""
        # An entity may have been loaded since it was queued, by another query in the same level.
        ids_to_load = sorted(
            entity_id for entity_id in entity_ids if (model_class, entity_id) not in self._entities_by_model_and_id
        )
        if not ids_to_load:
            return
        found_entities = self._sg.find(
            model_class.__entity_type__, [["id", "in", ids_to_load]], model_class._shotgun_field_names()
        )
        for shotgun_data in found_entities:
            self.add_shotgun_data(model_class, shotgun_data)

        missing_ids = [
            entity_id for entity_id in ids_to_load if (model_class, entity_id) not in self._entities_by_model_and_id
        ]
        if missing_ids:
            missing_entities = ", ".join(f"{model_class.__entity_type__} {entity_id}" for entity_id in missing_ids)
            raise SGModelError(
                f"Couldn't load the linked {missing_entities}. It may have been deleted, or you may not have "
                f"permission to see it."
            )

    def _validate_all_entities(self) -> None:
        """Swap link dicts for the loaded models, then validate every entity this loader built or updated."""
        for key, values in self._unvalidated_values.items():
            entity = self._entities_by_model_and_id[key]
            model_class = type(entity)
            linked_model_classes_by_field = model_class._linked_model_classes_by_field()
            values_with_models = {
                field_name: self._replace_links_with_models(value, linked_model_classes_by_field.get(field_name, []))
                for field_name, value in values.items()
            }
            # Validate in place, so every model that links to this entity keeps pointing at the same object.
            model_class.__pydantic_validator__.validate_python(values_with_models, self_instance=entity)
            entity._remember_saved_state()
        self._unvalidated_values.clear()

    def _replace_links_with_models(self, value: Any, linked_model_classes: list[type[SGModel]]) -> Any:
        """Swap Shotgun link dicts in a field value (alone or in a list) for the loaded models."""
        if isinstance(value, list):
            return [self._replace_links_with_models(item, linked_model_classes) for item in value]
        if not _is_shotgun_link(value):
            return value
        linked_model_class = _model_class_for_link(value, linked_model_classes)
        if linked_model_class is None:
            return value
        return self._entities_by_model_and_id[(linked_model_class, value["id"])]


def update_entities_from_shotgun(
    sg: Shotgun, entities_and_shotgun_data: Sequence[tuple[SGModel, Mapping[str, Any]]]
) -> None:
    """Update models in place with Shotgun's reply to creating or updating them.

    Links in the reply that point at models the entities already link to keep those same model objects. Any other
    linked entities are loaded from Shotgun.

    Args:
        sg: The Shotgun connection to load linked entities with.
        entities_and_shotgun_data: Each saved model, paired with the entity data Shotgun returned for it.
    """
    loader = EntityLoader(sg)
    for entity, _ in entities_and_shotgun_data:
        loader.remember_existing_entity(entity)
    for entity, shotgun_data in entities_and_shotgun_data:
        loader.add_shotgun_data(type(entity), shotgun_data, into=entity)
    loader.load_linked_entities()


def _is_shotgun_link(value: Any) -> bool:
    """Whether ``value`` is a Shotgun entity link, like ``{"type": "Project", "id": 1, "name": "Big Buck Bunny"}``."""
    return isinstance(value, dict) and "type" in value and "id" in value


def _shotgun_links_in(value: Any) -> list[dict[str, Any]]:
    """The Shotgun entity links in a field value, which may be a single link, a list of links, or neither."""
    values = value if isinstance(value, list) else [value]
    return [item for item in values if _is_shotgun_link(item)]


def _model_class_for_link(link: dict[str, Any], model_classes: list[type[SGModel]]) -> type[SGModel] | None:
    """The first of ``model_classes`` that matches the link's entity type, or ``None`` if none do."""
    for model_class in model_classes:
        if model_class.__entity_type__ == link["type"]:
            return model_class
    return None
