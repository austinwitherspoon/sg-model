"""The :class:`SGModel` base class used to define Shotgun entities.

Example:
    >>> from sg_model import SGModel
    >>> class Shot(SGModel, entity_type="Shot"):
    ...     code: str
    ...     sg_cut_in: int | None = None
    >>> shot = Shot(code="SH010", sg_cut_in=1001)
    >>> shot.__entity_type__
    'Shot'
"""

import copy
from collections.abc import Coroutine, Iterable, Mapping, Sequence
from contextvars import ContextVar
from typing import Any, ClassVar

from pydantic import (
    BaseModel,
    ConfigDict,
    PrivateAttr,
    SerializationInfo,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)
from sg_utils import AsyncShotgun
from shotgun_api3.shotgun import Shotgun
from typing_extensions import Self

from sg_model._entity_loader import EntityLoader, apply_shotgun_results_to_models, apply_shotgun_results_to_models_async
from sg_model._model_comparison import build_comparison_values_for_model
from sg_model._model_serialization import serialize_entity_with_shallow_links
from sg_model._shotgun_links import (
    _find_caller_locals_outside_package,
    convert_to_shotgun_value,
    find_linked_model_classes_by_field,
)
from sg_model.exceptions import SGModelError
from sg_model.filtering import Filter, Mapped, _FilterModelMetaclass, mapped_field

_query_caller_locals: ContextVar[dict[str, Any] | None] = ContextVar("_query_caller_locals", default=None)


def _prepare_filters(filters: Sequence[list[Any] | dict[str, Any] | Filter] | Filter) -> Any:
    """Convert model values and filter expressions to Shotgun filters."""
    raw_filters = (
        [filters.to_shotgun()]
        if isinstance(filters, Filter)
        else [item.to_shotgun() if isinstance(item, Filter) else item for item in filters]
    )
    return convert_to_shotgun_value(raw_filters)


class SGModel(BaseModel, metaclass=_FilterModelMetaclass):
    """Base class for all Shotgun entity models.

    Create one subclass per Shotgun entity type, and list the fields you want to work with as typed attributes. Pass
    the Shotgun entity type name with ``entity_type="..."``. If you leave ``entity_type`` out, a subclass of another
    model keeps its parent's entity type, and a direct subclass of ``SGModel`` uses its class name (so
    ``class Shot(SGModel)`` maps to the ``"Shot"`` entity).

    A field whose type is another model (or a union or list of models) is an entity link. When you load an entity
    from Shotgun, every linked entity is automatically loaded as its model too.

    Comparing two models with ``==`` checks all of their own field values, while comparing linked entities only by
    their Shotgun entity type and ``id``. Converting a model to a dictionary with ``model_dump()`` replaces linked
    entities with short link dictionaries (``type``, ``id``, and an optional ``name``) instead of dumping all of the
    linked entities' fields.

    Every model has an ``id`` field, which starts as ``None`` until the entity exists in Shotgun.

    By default, :meth:`update` only sends fields that changed since the entity was loaded or last saved. Pass
    ``update_changed_fields_only=False`` in the class header if you want :meth:`update` to always send every field.

    Example:
        >>> class Version(SGModel, entity_type="Version"):
        ...     code: str
        ...     description: str | None = None
        >>> Version.__entity_type__
        'Version'
        >>> version = Version(code="SH010_comp_v001")
        >>> version.id is None
        True
    """

    model_config = ConfigDict(validate_assignment=True)

    __entity_type__: ClassVar[str] = ""
    """The Shotgun entity type this model maps to, such as ``"Shot"`` or ``"CustomEntity01"``."""

    __update_changed_fields_only__: ClassVar[bool] = True
    """Whether :meth:`update` sends only changed fields (``True``) or every field (``False``)."""

    id: Mapped[int | None] = mapped_field(default=None)
    """The Shotgun ID of the entity, or ``None`` if it has not been created yet."""

    _last_saved_shotgun_data: dict[str, Any] = PrivateAttr(default_factory=dict)
    """Snapshot of the field values known to match Shotgun (empty if never synced)."""

    _initial_default_field_values: dict[str, Any] = PrivateAttr(default_factory=dict)
    """Initial values of unset default fields, used to detect in-place mutations on manually constructed models."""

    def model_post_init(self, context: Any, /) -> None:
        """Snapshot initial values of fields that were not explicitly set so in-place mutations are detected."""
        self._initial_default_field_values = {
            field_name: copy.deepcopy(getattr(self, field_name))
            for field_name in self._get_shotgun_field_names()
            if field_name not in self.model_fields_set
        }

    def __init_subclass__(
        cls,
        entity_type: str | None = None,
        update_changed_fields_only: bool | None = None,
        **kwargs: Any,
    ) -> None:
        """Record which Shotgun entity type a subclass maps to and whether updates send only changed fields.

        Args:
            entity_type: The Shotgun entity type name, such as ``"Shot"``. If omitted, inherits the parent model's
                entity type, or falls back to the class name for direct subclasses of ``SGModel``.
            update_changed_fields_only: Whether :meth:`update` sends only fields that changed. If omitted, inherits
                the parent model's setting (which defaults to ``True``).
            **kwargs: Additional keyword arguments passed through to Pydantic.
        """
        super().__init_subclass__(**kwargs)
        # Priority order: explicit class argument -> inherited from parent model -> Python class name.
        cls.__entity_type__ = entity_type or cls.__entity_type__ or cls.__name__
        if update_changed_fields_only is not None:
            cls.__update_changed_fields_only__ = update_changed_fields_only

    def __eq__(self, other: object) -> bool:
        """Compare this model's own field values, comparing linked entities only by Shotgun entity type and ``id``.

        Whether a model has been saved or loaded from Shotgun does not affect equality. Models of different Python
        classes are never equal when compared directly.

        Args:
            other: The object to compare against this model.

        Returns:
            ``True`` if both models have the same Python class, the same own field values, and the same link
            identities; ``False`` otherwise.

        Example:
            >>> class Shot(SGModel):
            ...     code: str
            >>> Shot(id=1, code="SH010") == Shot(id=1, code="SH010")
            True
        """
        if not isinstance(other, SGModel):
            return NotImplemented
        if type(self) is not type(other):
            return False
        return build_comparison_values_for_model(self) == build_comparison_values_for_model(other)

    @model_validator(mode="before")
    @classmethod
    def _reject_mismatched_shotgun_entity_type(cls, value: Any) -> Any:
        """Reject dictionaries whose Shotgun ``type`` does not match this model's entity type."""
        if (
            isinstance(value, Mapping)
            and "type" not in cls.model_fields
            and "type" in value
            and value["type"] != cls.__entity_type__
        ):
            raise ValueError(f"Expected a {cls.__entity_type__} entity, got {value['type']!r}.")
        return value

    @model_serializer(mode="wrap")
    def _serialize_model_with_shallow_links(
        self,
        default_serializer: SerializerFunctionWrapHandler,
        serialization_info: SerializationInfo,
    ) -> dict[str, Any]:
        """Serialize this model normally at the top level, or as a short link dictionary inside another model."""
        return serialize_entity_with_shallow_links(self, default_serializer, serialization_info)

    @classmethod
    def find(
        cls,
        sg: Shotgun,
        filters: Sequence[list[Any] | dict[str, Any] | Filter] | Filter = (),
        order: Sequence[dict[str, str]] | None = None,
        limit: int = 0,
    ) -> list[Self]:
        """Find every entity of this model's type that matches the given Shotgun filters.

        Only the fields declared on the model are requested from Shotgun. Linked entities are automatically loaded
        as their models too, along with any entities they link to, and so on. Each linked entity is loaded once and
        shared, so two shots in the same project point to the exact same ``Project`` object.

        Args:
            sg: The Shotgun connection to query.
            filters: Shotgun filters, such as ``[["code", "is", "SH010"]]``, or a filter expression.
                You can pass models directly as filter values. Omit to find every entity of this type.
            order: How to sort the results, such as ``[{"field_name": "code", "direction": "asc"}]``.
            limit: Maximum number of entities to return. ``0`` means no limit.

        Returns:
            The matching entities as validated model instances.

        Raises:
            SGModelError: If a linked entity cannot be loaded from Shotgun.
            pydantic.ValidationError: If the data from Shotgun does not match the model's field types.

        Example:
            >>> shots = Shot.find(sg, [["project", "is", project], ["sg_status_list", "is", "ip"]])  # doctest: +SKIP
            >>> [shot.code for shot in shots]  # doctest: +SKIP
            ['SH010', 'SH020']
        """
        # shotgun_api3 types ``order`` as a TypedDict list, which plain dict lists do not satisfy for type checkers.
        shotgun_sort_order: list[Any] | None = list(order) if order else None
        shotgun_filters = _prepare_filters(filters)
        raw_entities_from_shotgun = sg.find(
            cls.__entity_type__,
            shotgun_filters,
            cls._get_shotgun_field_names(),
            order=shotgun_sort_order,
            limit=limit,
        )

        entity_loader = EntityLoader(sg)
        loaded_models = [
            entity_loader.add_raw_shotgun_entity(cls, raw_entity_data) for raw_entity_data in raw_entities_from_shotgun
        ]
        entity_loader.load_all_linked_entities_and_validate()
        return loaded_models

    @classmethod
    def find_async(
        cls,
        sg: AsyncShotgun,
        filters: Sequence[list[Any] | dict[str, Any] | Filter] | Filter = (),
        order: Sequence[dict[str, str]] | None = None,
        limit: int = 0,
    ) -> Coroutine[Any, Any, list[Self]]:
        """Find matching entities asynchronously, including their linked models.

        Accepts the same filters, ordering and limit as :meth:`find`.

        Args:
            sg: The async Shotgun connection to query.
            filters: Shotgun filters or a filter expression.
            order: Sort order for the results.
            limit: Maximum number of entities, or zero for no limit.

        Returns:
            The matching validated models.

        Raises:
            SGModelError: If a linked entity cannot be loaded.
            pydantic.ValidationError: If returned data does not match the model.

        Example:
            >>> shots = await Shot.find_async(sg, [["code", "is", "SH010"]])  # doctest: +SKIP
        """
        caller_locals = _query_caller_locals.get()
        if caller_locals is None:
            caller_locals = _find_caller_locals_outside_package()

        async def run_query() -> list[Self]:
            """Query and hydrate entities using the namespace captured by the caller."""
            raw_entities = await sg.find(
                cls.__entity_type__,
                _prepare_filters(filters),
                cls._get_shotgun_field_names(),
                order=list(order) if order else None,
                limit=limit,
            )
            loader = EntityLoader(sg, caller_locals)
            models = [loader.add_raw_shotgun_entity(cls, raw_entity) for raw_entity in raw_entities]
            await loader.load_all_linked_entities_and_validate_async()
            return models

        return run_query()

    @classmethod
    def find_one(
        cls,
        sg: Shotgun,
        filters: Sequence[list[Any] | dict[str, Any] | Filter] | Filter = (),
        order: Sequence[dict[str, str]] | None = None,
    ) -> Self | None:
        """Find the first entity of this model's type that matches the given Shotgun filters.

        Works just like :meth:`find`, but returns a single model instead of a list.

        Args:
            sg: The Shotgun connection to query.
            filters: Shotgun filters, such as ``[["code", "is", "SH010"]]``, or a filter expression.
            order: How to sort the results before picking the first one.

        Returns:
            The first matching entity, or ``None`` if nothing matches.

        Raises:
            SGModelError: If a linked entity cannot be loaded from Shotgun.
            pydantic.ValidationError: If the data from Shotgun does not match the model's field types.

        Example:
            >>> shot = Shot.find_one(sg, [["code", "is", "SH010"]])  # doctest: +SKIP
            >>> shot.project.name  # doctest: +SKIP
            'Big Buck Bunny'
        """
        matching_entities = cls.find(sg, filters, order=order, limit=1)
        return matching_entities[0] if matching_entities else None

    @classmethod
    def find_one_async(
        cls,
        sg: AsyncShotgun,
        filters: Sequence[list[Any] | dict[str, Any] | Filter] | Filter = (),
        order: Sequence[dict[str, str]] | None = None,
    ) -> Coroutine[Any, Any, Self | None]:
        """Find the first matching entity asynchronously.

        Args:
            sg: The async Shotgun connection to query.
            filters: Shotgun filters or a filter expression.
            order: Sort order before picking the first result.

        Returns:
            The first matching model, or ``None``.

        Raises:
            SGModelError: If a linked entity cannot be loaded.
            pydantic.ValidationError: If returned data does not match the model.

        Example:
            >>> shot = await Shot.find_one_async(sg, [["code", "is", "SH010"]])  # doctest: +SKIP
        """
        caller_locals = _find_caller_locals_outside_package()

        async def first_result() -> Self | None:
            """Return the first result of the query, if any."""
            token = _query_caller_locals.set(caller_locals)
            try:
                query = cls.find_async(sg, filters, order=order, limit=1)
            finally:
                _query_caller_locals.reset(token)
            matching_entities = await query
            return matching_entities[0] if matching_entities else None

        return first_result()

    def create(self, sg: Shotgun) -> None:
        """Create this entity in Shotgun.

        Every field that is not ``None`` is sent to Shotgun. Afterwards, this model is updated in place with the new
        ``id`` and any default values Shotgun filled in automatically (such as ``sg_status_list`` or ``created_by``).

        Args:
            sg: The Shotgun connection to use.

        Raises:
            SGModelError: If this entity already has an ``id``, or links to another model that has not been created yet.

        Example:
            >>> shot = Shot(code="SH010", project=project)  # doctest: +SKIP
            >>> shot.create(sg)  # doctest: +SKIP
            >>> shot.id  # doctest: +SKIP
            1234
        """
        created_entity_data = sg.create(
            self.__entity_type__,
            self._build_data_for_create(),
            self._get_shotgun_field_names(),
        )
        apply_shotgun_results_to_models(sg, [(self, created_entity_data)])

    async def create_async(self, sg: AsyncShotgun) -> None:
        """Create this entity asynchronously, updating it with the returned fields as in :meth:`create`.

        Args:
            sg: The async Shotgun connection to use.

        Raises:
            SGModelError: If this entity already exists or a linked model has not been created.

        Example:
            >>> await shot.create_async(sg)  # doctest: +SKIP
        """
        data = await sg.create(self.__entity_type__, self._build_data_for_create(), self._get_shotgun_field_names())
        await apply_shotgun_results_to_models_async(sg, [(self, data)])

    def update(self, sg: Shotgun) -> None:
        """Save changes on this entity to Shotgun.

        Only the fields that changed since the entity was loaded or last saved are sent, unless this model was
        defined with ``update_changed_fields_only=False``. If nothing changed, Shotgun is not contacted at all.

        Args:
            sg: The Shotgun connection to use.

        Raises:
            SGModelError: If this entity has no ``id``, or links to another model that has not been created yet.

        Example:
            >>> shot = Shot.find_one(sg, [["code", "is", "SH010"]])  # doctest: +SKIP
            >>> shot.sg_status_list = "fin"  # doctest: +SKIP
            >>> shot.update(sg)  # doctest: +SKIP
        """
        entity_id = self._get_required_id("update")
        fields_to_update = self._build_data_for_update()
        if not fields_to_update:
            return

        updated_entity_data = sg.update(self.__entity_type__, entity_id, fields_to_update)
        apply_shotgun_results_to_models(sg, [(self, updated_entity_data)], partial_models=(self,))

    async def update_async(self, sg: AsyncShotgun) -> None:
        """Save changed fields asynchronously, with the same behavior as :meth:`update`.

        Args:
            sg: The async Shotgun connection to use.

        Raises:
            SGModelError: If this entity has no ID or a linked model has not been created.

        Example:
            >>> await shot.update_async(sg)  # doctest: +SKIP
        """
        entity_id = self._get_required_id("update")
        fields = self._build_data_for_update()
        if not fields:
            return
        data = await sg.update(self.__entity_type__, entity_id, fields)
        await apply_shotgun_results_to_models_async(sg, [(self, data)], partial_models=(self,))

    def delete(self, sg: Shotgun) -> None:
        """Delete (move to trash) this entity in Shotgun.

        The model keeps its ``id`` so you can still restore the entity later with :meth:`revive`.

        Args:
            sg: The Shotgun connection to use.

        Raises:
            SGModelError: If this entity has no ``id``, or is already deleted in Shotgun.

        Example:
            >>> shot.delete(sg)  # doctest: +SKIP
        """
        entity_id = self._get_required_id("delete")
        was_deleted = sg.delete(self.__entity_type__, entity_id)
        if not was_deleted:
            raise SGModelError(f"Couldn't delete {self.__entity_type__} {entity_id} because it's already deleted.")

    async def delete_async(self, sg: AsyncShotgun) -> None:
        """Delete this entity asynchronously, preserving its ID.

        Args:
            sg: The async Shotgun connection to use.

        Raises:
            SGModelError: If this entity has no ID or is already deleted.

        Example:
            >>> await shot.delete_async(sg)  # doctest: +SKIP
        """
        entity_id = self._get_required_id("delete")
        if not await sg.delete(self.__entity_type__, entity_id):
            raise SGModelError(f"Couldn't delete {self.__entity_type__} {entity_id} because it's already deleted.")

    def revive(self, sg: Shotgun) -> None:
        """Restore a deleted entity from Shotgun's trash.

        Args:
            sg: The Shotgun connection to use.

        Raises:
            SGModelError: If this entity has no ``id``, or is not currently deleted in Shotgun.

        Example:
            >>> shot.delete(sg)  # doctest: +SKIP
            >>> shot.revive(sg)  # doctest: +SKIP
        """
        entity_id = self._get_required_id("revive")
        was_revived = sg.revive(self.__entity_type__, entity_id)
        if not was_revived:
            raise SGModelError(f"Couldn't revive {self.__entity_type__} {entity_id} because it's not deleted.")

    async def revive_async(self, sg: AsyncShotgun) -> None:
        """Restore a deleted entity asynchronously.

        Args:
            sg: The async Shotgun connection to use.

        Raises:
            SGModelError: If this entity has no ID or is not deleted.

        Example:
            >>> await shot.revive_async(sg)  # doctest: +SKIP
        """
        entity_id = self._get_required_id("revive")
        if not await sg.revive(self.__entity_type__, entity_id):
            raise SGModelError(f"Couldn't revive {self.__entity_type__} {entity_id} because it's not deleted.")

    @classmethod
    def _get_shotgun_field_names(cls) -> list[str]:
        """Return the Shotgun field names declared on this model, excluding ``id`` (which Shotgun always returns)."""
        return [field_name for field_name in cls.model_fields if field_name != "id"]

    @classmethod
    def _get_linked_model_classes_by_field(
        cls, caller_locals: dict[str, Any] | None = None
    ) -> dict[str, list[type["SGModel"]]]:
        """Return a mapping from each entity link field name to the model classes it can link to.

        Example:
            >>> class Shot(SGModel):
            ...     code: str
            >>> class Task(SGModel):
            ...     content: str
            ...     entity: Shot | None = None
            >>> Task._get_linked_model_classes_by_field()
            {'entity': [<class 'sg_model.model.Shot'>]}
        """
        return find_linked_model_classes_by_field(cls, caller_locals)

    def _get_currently_linked_models(self) -> list["SGModel"]:
        """Return every ``SGModel`` instance that this model's link fields currently point to."""
        linked_models: list[SGModel] = []
        for field_name in self._get_linked_model_classes_by_field():
            field_value = getattr(self, field_name)
            candidate_values = field_value if isinstance(field_value, list) else [field_value]
            linked_models.extend(item for item in candidate_values if isinstance(item, SGModel))
        return linked_models

    def _get_required_id(self, action_name: str) -> int:
        """Return this entity's ``id``, or raise a helpful error if the entity has not been created yet."""
        if self.id is None:
            raise SGModelError(
                f"Can't {action_name} this {self.__entity_type__} because the {self.__entity_type__} has no id yet. "
                f"Create it with create(), or load it with find()."
            )
        return self.id

    def _convert_all_fields_to_shotgun_data(self) -> dict[str, Any]:
        """Convert every declared field (except ``id``) into the values Shotgun expects, with models as link dicts."""
        shotgun_field_values: dict[str, Any] = {}
        for field_name in self._get_shotgun_field_names():
            try:
                shotgun_field_values[field_name] = convert_to_shotgun_value(getattr(self, field_name))
            except SGModelError as error:
                raise SGModelError(
                    f"Can't save the {field_name!r} field of this {self.__entity_type__}. {error}"
                ) from None
        return shotgun_field_values

    def _build_data_for_create(self) -> dict[str, Any]:
        """Build the field dictionary to send when creating this entity (every field that is not ``None``)."""
        if self.id is not None:
            raise SGModelError(
                f"{self.__entity_type__} {self.id} already exists in Shotgun, so it can't be created again. "
                f"Use update() to save changes to it."
            )
        all_shotgun_values = self._convert_all_fields_to_shotgun_data()
        return {
            field_name: field_value for field_name, field_value in all_shotgun_values.items() if field_value is not None
        }

    def _build_data_for_update(self) -> dict[str, Any]:
        """Build the field dictionary to send to Shotgun when updating this entity (empty if nothing changed)."""
        current_shotgun_values = self._convert_all_fields_to_shotgun_data()

        if not self.__update_changed_fields_only__:
            return current_shotgun_values

        return {
            field_name: field_value
            for field_name, field_value in current_shotgun_values.items()
            if self._field_has_unsaved_change(field_name, field_value)
        }

    def _field_has_unsaved_change(self, field_name: str, current_shotgun_value: Any) -> bool:
        """Return ``True`` if ``field_name`` differs from its known saved state, was set, or was mutated in place."""
        if field_name in self._last_saved_shotgun_data:
            return bool(current_shotgun_value != self._last_saved_shotgun_data[field_name])
        if field_name in self.model_fields_set:
            return True
        return field_name in self._initial_default_field_values and bool(
            getattr(self, field_name) != self._initial_default_field_values[field_name]
        )

    def _remember_saved_state(self, field_names: Iterable[str] | None = None) -> None:
        """Save a snapshot of field values known to match Shotgun so future :meth:`update` calls detect changes.

        Args:
            field_names: Specific field names whose current values were confirmed by Shotgun (such as the fields
                returned by a partial ``update()``). If ``None``, every declared field is recorded as known.
        """
        all_shotgun_values = self._convert_all_fields_to_shotgun_data()
        if field_names is None:
            self._last_saved_shotgun_data = all_shotgun_values
            self._initial_default_field_values.clear()
            return

        for field_name in field_names:
            if field_name in all_shotgun_values:
                self._last_saved_shotgun_data[field_name] = all_shotgun_values[field_name]
                self._initial_default_field_values.pop(field_name, None)
