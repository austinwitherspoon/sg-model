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

import sys
from collections.abc import Mapping, Sequence
from contextvars import ContextVar
from functools import cache
from typing import Any, ClassVar, ForwardRef, cast, get_args, get_origin

from pydantic import (
    BaseModel,
    ConfigDict,
    PrivateAttr,
    SerializationInfo,
    SerializerFunctionWrapHandler,
    TypeAdapter,
    model_serializer,
)
from shotgun_api3.shotgun import Shotgun
from typing_extensions import Self

from sg_model._loader import EntityLoader, update_entities_from_shotgun
from sg_model.exceptions import SGModelError

_serializing_entity: ContextVar[bool] = ContextVar("sg_model_serializing_entity", default=False)
_link_serializer = TypeAdapter(dict[str, Any]).serializer
_SerializationMask = set[int] | set[str] | Mapping[int, Any] | Mapping[str, Any] | None


class SGModel(BaseModel):
    """Base class for all Shotgun entity models.

    Subclass it once per entity type, and declare the fields you want to work with as annotated attributes. Pass the
    Shotgun entity type as the ``entity_type`` class argument. If you leave it out, a subclass of another model keeps
    its parent's entity type, and a direct subclass of ``SGModel`` uses its class name, so ``class Shot(SGModel)``
    maps to the ``Shot`` entity.

    A field whose type is another model (or a union or list of models) is an entity link. When you load an entity,
    the entities it links to are loaded as models too.

    Equality compares this model's own values, but linked entities only by Shotgun type and id. Model dumps
    replace linked entities with ``type``, ``id``, and an optional ``name`` instead of following their links.

    Every model has an ``id``, which is ``None`` until the entity exists in Shotgun.

    By default, :meth:`update` only sends the fields that changed since the entity was loaded or last saved. Pass
    ``update_changed_fields_only=False`` as a class argument to always send every field instead.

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

    id: int | None = None
    """The Shotgun ID of the entity, or ``None`` if it has not been created yet."""

    _last_saved_shotgun_data: dict[str, Any] | None = PrivateAttr(default=None)
    """The fields as they were last loaded from or saved to Shotgun, or ``None`` if they never were."""

    def __init_subclass__(
        cls,
        entity_type: str | None = None,
        update_changed_fields_only: bool | None = None,
        **kwargs: Any,
    ) -> None:
        """Record which Shotgun entity type a subclass maps to, and how it is updated.

        Args:
            entity_type: The Shotgun entity type, e.g. ``"Shot"``. Defaults to the parent model's entity type, or
                the class name for direct subclasses of ``SGModel``.
            update_changed_fields_only: Whether :meth:`update` sends only the fields that changed. Defaults to the
                parent model's setting, which is ``True`` unless changed.
            **kwargs: Passed through to Pydantic.
        """
        super().__init_subclass__(**kwargs)
        cls.__entity_type__ = entity_type or cls.__entity_type__ or cls.__name__
        if update_changed_fields_only is not None:
            cls.__update_changed_fields_only__ = update_changed_fields_only

    def __eq__(self, other: object) -> bool:
        """Compare this entity's values, comparing linked entities only by Shotgun type and id.

        Saved-state tracking does not affect equality. Models of different Python classes are not equal.

        Args:
            other: The value to compare with this model.

        Returns:
            Whether both models have the same own values and link identities.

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
        return self._comparison_values() == other._comparison_values()

    def _comparison_values(self) -> dict[str, Any]:
        """Return declared and extra field values with entity links reduced to their identity."""
        values = {field_name: getattr(self, field_name) for field_name in type(self).model_fields}
        values.update(self.__pydantic_extra__ or {})
        return {field_name: _value_for_comparison(value) for field_name, value in values.items()}

    @model_serializer(mode="wrap")
    def _serialize_entity(self, handler: SerializerFunctionWrapHandler, info: SerializationInfo) -> dict[str, Any]:
        """Serialize this entity normally at the root, or as a shallow link inside another entity."""
        if _serializing_entity.get():
            link: dict[str, Any] = {"type": self.__entity_type__, "id": self.id}
            for field_name in ("name", "code", "content"):
                name = getattr(self, field_name, None)
                if name is not None:
                    link["name"] = name
                    break
            # Both APIs accept the same masks, but the core serializer separates int and str key types.
            return _link_serializer.to_python(
                link,
                mode=info.mode,
                include=cast(_SerializationMask, info.include),
                exclude=cast(_SerializationMask, info.exclude),
            )

        token = _serializing_entity.set(True)
        try:
            # Copy link objects so Pydantic does not reject self-links before their serializers run.
            return handler(_copy_model_with_entity_links(self))
        finally:
            _serializing_entity.reset(token)

    @classmethod
    def find(
        cls,
        sg: Shotgun,
        filters: Sequence[list[Any] | dict[str, Any]] = (),
        order: Sequence[dict[str, str]] | None = None,
        limit: int = 0,
    ) -> list[Self]:
        """Find every entity of this model's type that matches the filters.

        Only the fields declared on the model are requested. Linked entities are loaded as their models too, along
        with the entities they link to, and so on. Each linked entity is loaded once and shared, so two shots in the
        same project point at the same ``Project`` object.

        Args:
            sg: The Shotgun connection to use.
            filters: Shotgun filters, e.g. ``[["code", "is", "SH010"]]``. Models can be used as filter values, e.g.
                ``[["project", "is", project]]``. Leave out to find every entity.
            order: How to sort the results, e.g. ``[{"field_name": "code", "direction": "asc"}]``.
            limit: The most entities to return. ``0`` means no limit.

        Returns:
            The matching entities.

        Raises:
            SGModelError: If a linked entity can't be loaded.
            pydantic.ValidationError: If the data from Shotgun doesn't match the model's field types.

        Example:
            >>> shots = Shot.find(sg, [["project", "is", project], ["sg_status_list", "is", "ip"]])  # doctest: +SKIP
            >>> [shot.code for shot in shots]  # doctest: +SKIP
            ['SH010', 'SH020']
        """
        # shotgun_api3 types ``order`` as a TypedDict, which plain dicts don't satisfy.
        shotgun_order: list[Any] | None = list(order) if order else None
        found_entities = sg.find(
            cls.__entity_type__,
            _to_shotgun_value(list(filters)),
            cls._shotgun_field_names(),
            order=shotgun_order,
            limit=limit,
        )
        loader = EntityLoader(sg)
        entities = [loader.add_shotgun_data(cls, shotgun_data) for shotgun_data in found_entities]
        loader.load_linked_entities()
        return entities

    @classmethod
    def find_one(
        cls,
        sg: Shotgun,
        filters: Sequence[list[Any] | dict[str, Any]] = (),
        order: Sequence[dict[str, str]] | None = None,
    ) -> Self | None:
        """Find the first entity of this model's type that matches the filters.

        Works just like :meth:`find`, but returns a single entity.

        Args:
            sg: The Shotgun connection to use.
            filters: Shotgun filters, e.g. ``[["code", "is", "SH010"]]``.
            order: How to sort the results before picking the first one.

        Returns:
            The first matching entity, or ``None`` if nothing matches.

        Raises:
            SGModelError: If a linked entity can't be loaded.
            pydantic.ValidationError: If the data from Shotgun doesn't match the model's field types.

        Example:
            >>> shot = Shot.find_one(sg, [["code", "is", "SH010"]])  # doctest: +SKIP
            >>> shot.project.name  # doctest: +SKIP
            'Big Buck Bunny'
        """
        entities = cls.find(sg, filters, order=order, limit=1)
        return entities[0] if entities else None

    def create(self, sg: Shotgun) -> None:
        """Create this entity in Shotgun.

        Every field with a value is sent. Afterwards, the model holds the new entity's ``id`` and any values Shotgun
        filled in, such as a default ``sg_status_list``.

        Args:
            sg: The Shotgun connection to use.

        Raises:
            SGModelError: If the entity already has an id, or links to an entity that hasn't been created yet.

        Example:
            >>> shot = Shot(code="SH010", project=project)  # doctest: +SKIP
            >>> shot.create(sg)  # doctest: +SKIP
            >>> shot.id  # doctest: +SKIP
            1234
        """
        shotgun_data = sg.create(self.__entity_type__, self._data_for_create(), self._shotgun_field_names())
        update_entities_from_shotgun(sg, [(self, shotgun_data)])

    def update(self, sg: Shotgun) -> None:
        """Save changes to this entity to Shotgun.

        Only the fields that changed since the entity was loaded or last saved are sent, unless the model was
        defined with ``update_changed_fields_only=False``. If nothing changed, Shotgun isn't contacted at all.

        Args:
            sg: The Shotgun connection to use.

        Raises:
            SGModelError: If the entity has no id, or links to an entity that hasn't been created yet.

        Example:
            >>> shot = Shot.find_one(sg, [["code", "is", "SH010"]])  # doctest: +SKIP
            >>> shot.sg_status_list = "fin"  # doctest: +SKIP
            >>> shot.update(sg)  # doctest: +SKIP
        """
        entity_id = self._require_id("update")
        data = self._data_for_update()
        if not data:
            return
        shotgun_data = sg.update(self.__entity_type__, entity_id, data)
        update_entities_from_shotgun(sg, [(self, shotgun_data)])

    def delete(self, sg: Shotgun) -> None:
        """Delete (retire) this entity in Shotgun.

        The model keeps its ``id``, so you can bring the entity back with :meth:`revive`.

        Args:
            sg: The Shotgun connection to use.

        Raises:
            SGModelError: If the entity has no id, or is already deleted.

        Example:
            >>> shot.delete(sg)  # doctest: +SKIP
        """
        entity_id = self._require_id("delete")
        if not sg.delete(self.__entity_type__, entity_id):
            raise SGModelError(f"Couldn't delete {self.__entity_type__} {entity_id} because it's already deleted.")

    def revive(self, sg: Shotgun) -> None:
        """Bring back an entity that was deleted.

        Args:
            sg: The Shotgun connection to use.

        Raises:
            SGModelError: If the entity has no id, or is not deleted.

        Example:
            >>> shot.delete(sg)  # doctest: +SKIP
            >>> shot.revive(sg)  # doctest: +SKIP
        """
        entity_id = self._require_id("revive")
        if not sg.revive(self.__entity_type__, entity_id):
            raise SGModelError(f"Couldn't revive {self.__entity_type__} {entity_id} because it's not deleted.")

    @classmethod
    def _shotgun_field_names(cls) -> list[str]:
        """The Shotgun fields this model declares, apart from ``id``, which Shotgun always returns."""
        return [field_name for field_name in cls.model_fields if field_name != "id"]

    @classmethod
    def _linked_model_classes_by_field(cls) -> dict[str, list[type["SGModel"]]]:
        """Map each entity link field to the models it can link to.

        Example:
            >>> class Shot(SGModel):
            ...     code: str
            >>> class Task(SGModel):
            ...     content: str
            ...     entity: Shot | None = None
            >>> Task._linked_model_classes_by_field()
            {'entity': [<class 'sg_model.model.Shot'>]}
        """
        return _find_linked_model_classes_by_field(cls)

    def _linked_models(self) -> list["SGModel"]:
        """Every model this entity's link fields currently point at."""
        linked_models: list[SGModel] = []
        for field_name in self._linked_model_classes_by_field():
            value = getattr(self, field_name)
            values = value if isinstance(value, list) else [value]
            linked_models.extend(item for item in values if isinstance(item, SGModel))
        return linked_models

    def _require_id(self, action: str) -> int:
        """Return this entity's id, or raise a helpful error if it hasn't been created yet."""
        if self.id is None:
            raise SGModelError(
                f"Can't {action} this {self.__entity_type__} because the {self.__entity_type__} has no id yet. "
                f"Create it with create(), or load it with find()."
            )
        return self.id

    def _to_shotgun_data(self) -> dict[str, Any]:
        """Convert every field (apart from ``id``) to the values Shotgun expects, with links as link dicts."""
        shotgun_data = {}
        for field_name in self._shotgun_field_names():
            try:
                shotgun_data[field_name] = _to_shotgun_value(getattr(self, field_name))
            except SGModelError as error:
                raise SGModelError(
                    f"Can't save the {field_name!r} field of this {self.__entity_type__}. {error}"
                ) from None
        return shotgun_data

    def _data_for_create(self) -> dict[str, Any]:
        """The data to send to Shotgun to create this entity: every field that has a value."""
        if self.id is not None:
            raise SGModelError(
                f"{self.__entity_type__} {self.id} already exists in Shotgun, so it can't be created again. "
                f"Use update() to save changes to it."
            )
        return {field_name: value for field_name, value in self._to_shotgun_data().items() if value is not None}

    def _data_for_update(self) -> dict[str, Any]:
        """The data to send to Shotgun to update this entity. Empty if there is nothing to update."""
        current_data = self._to_shotgun_data()
        if not self.__update_changed_fields_only__:
            return current_data
        if self._last_saved_shotgun_data is None:
            # Never loaded from Shotgun (e.g. built by hand with an id), so send whatever was set on it.
            return {
                field_name: value for field_name, value in current_data.items() if field_name in self.model_fields_set
            }
        return {
            field_name: value
            for field_name, value in current_data.items()
            if value != self._last_saved_shotgun_data.get(field_name)
        }

    def _remember_saved_state(self) -> None:
        """Record the current field values as what's in Shotgun, so later changes can be detected."""
        self._last_saved_shotgun_data = self._to_shotgun_data()


def _value_for_comparison(value: Any) -> Any:
    """Reduce entity links in model values and containers to their Shotgun type and id."""
    if isinstance(value, SGModel):
        return (value.__entity_type__, value.id)
    if isinstance(value, BaseModel):
        fields = {field_name: getattr(value, field_name) for field_name in type(value).model_fields}
        fields.update(value.__pydantic_extra__ or {})
        return (type(value), _value_for_comparison(fields))
    if isinstance(value, dict):
        return {key: _value_for_comparison(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_value_for_comparison(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_value_for_comparison(item) for item in value)
    return value


def _copy_entity_links(value: Any) -> Any:
    """Copy linked models without walking their fields, including links inside ordinary model data."""
    if isinstance(value, SGModel):
        return value.model_copy()
    if isinstance(value, BaseModel):
        return _copy_model_with_entity_links(value)
    if isinstance(value, dict):
        return {key: _copy_entity_links(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_copy_entity_links(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_copy_entity_links(item) for item in value)
    return value


def _copy_model_with_entity_links(model: BaseModel) -> BaseModel:
    """Copy a model's field data with distinct linked instances, preserving its field-set tracking."""
    values = {field_name: getattr(model, field_name) for field_name in type(model).model_fields}
    values.update(model.__pydantic_extra__ or {})
    model_copy = model.model_copy(
        update={field_name: _copy_entity_links(value) for field_name, value in values.items()}
    )
    model_copy.__pydantic_fields_set__ = model.model_fields_set.copy()
    return model_copy


@cache
def _find_linked_model_classes_by_field(model_class: type[SGModel]) -> dict[str, list[type[SGModel]]]:
    """Map each of ``model_class``'s entity link fields to the models it can link to. Cached per model."""
    # Type hints can name models as strings, like ``list["HumanUser"]`` for a model defined further down. They are
    # looked up in the model's module, plus the namespace Pydantic recorded for models defined inside functions.
    namespace = {**vars(sys.modules[model_class.__module__]), **(model_class.__pydantic_parent_namespace__ or {})}
    linked_model_classes_by_field = {}
    for field_name, field_info in model_class.model_fields.items():
        linked_model_classes = _model_classes_in_type_hint(field_info.annotation, namespace)
        if linked_model_classes:
            linked_model_classes_by_field[field_name] = linked_model_classes
    return linked_model_classes_by_field


def _model_classes_in_type_hint(type_hint: Any, namespace: dict[str, Any]) -> list[type[SGModel]]:
    """Find the models a field's type hint links to, looking inside unions and lists.

    Dicts are skipped, so a field hinted as ``dict`` keeps Shotgun's raw link dict.

    Args:
        type_hint: The field's type hint.
        namespace: Where to look up models named by strings in the type hint, such as ``"HumanUser"``.

    Example:
        >>> class Shot(SGModel):
        ...     code: str
        >>> class Sequence(SGModel):
        ...     code: str
        >>> _model_classes_in_type_hint(list[Shot | Sequence] | None, {})
        [<class 'sg_model.model.Shot'>, <class 'sg_model.model.Sequence'>]
        >>> _model_classes_in_type_hint(list["Shot"], {"Shot": Shot})
        [<class 'sg_model.model.Shot'>]
        >>> _model_classes_in_type_hint(dict[str, Shot], {})
        []
    """
    if isinstance(type_hint, ForwardRef):
        type_hint = type_hint.__forward_arg__
    if isinstance(type_hint, str):
        # Evaluate the string the same way Python's typing.get_type_hints does.
        type_hint = eval(type_hint, namespace)
    origin = get_origin(type_hint)
    if origin is None:
        is_model_class = isinstance(type_hint, type) and issubclass(type_hint, SGModel)
        return [type_hint] if is_model_class else []
    if origin is dict:
        return []
    model_classes: list[type[SGModel]] = []
    for type_argument in get_args(type_hint):
        model_classes.extend(_model_classes_in_type_hint(type_argument, namespace))
    return model_classes


def _to_shotgun_value(value: Any) -> Any:
    """Convert a value to what Shotgun expects, replacing models (even inside lists and dicts) with link dicts.

    Example:
        >>> class Project(SGModel):
        ...     name: str
        >>> _to_shotgun_value([["project", "is", Project(id=1, name="Big Buck Bunny")]])
        [['project', 'is', {'type': 'Project', 'id': 1}]]
    """
    if isinstance(value, SGModel):
        if value.id is None:
            raise SGModelError(
                f"It links to a {value.__entity_type__} that has no id yet. "
                f"Create the {value.__entity_type__} in Shotgun first."
            )
        return {"type": value.__entity_type__, "id": value.id}
    if isinstance(value, list):
        return [_to_shotgun_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _to_shotgun_value(item) for key, item in value.items()}
    return value
