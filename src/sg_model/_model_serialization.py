"""Helpers for serializing ``SGModel`` instances with ``model_dump()`` and ``model_dump_json()``.

When you dump a model to a dictionary or JSON, its own fields are serialized normally, while any linked ``SGModel``
inside those fields is replaced with a short Shotgun-style link dictionary:
``{"type": "Project", "id": 1, "name": "Big Buck Bunny"}``.

Stopping at a short link dictionary has two benefits:

1. Circular links (where two models link back to each other) do not cause infinite loops.
2. Dumping one entity does not pull in an entire graph of related entities.
"""

from __future__ import annotations

from collections.abc import Mapping
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any, cast

from pydantic import BaseModel, SerializationInfo, SerializerFunctionWrapHandler, TypeAdapter

if TYPE_CHECKING:
    from sg_model.model import SGModel

# Tracks whether we are currently inside the top-level model's ``model_dump()`` call.
# - ``False`` means we are serializing the root model itself, so we serialize all of its own fields.
# - ``True`` means we have reached a linked model inside one of those fields, so we output a short link dict instead.
_is_serializing_nested_entity: ContextVar[bool] = ContextVar("sg_model_is_serializing_nested_entity", default=False)

# Used to serialize the short link dictionary while still respecting Pydantic's ``mode``, ``include``, and ``exclude``
# options passed to ``model_dump()``.
_shallow_link_dict_serializer = TypeAdapter(dict[str, Any]).serializer

# The field-filter type expected by Pydantic's internal ``to_python`` method for ``include`` and ``exclude``.
_FieldIncludeExcludeFilter = set[int] | set[str] | Mapping[int, Any] | Mapping[str, Any] | None

# Shotgun entities typically store their display label in one of these fields, checked in this order.
_DISPLAY_NAME_FIELDS = ("name", "code", "content")


def serialize_entity_with_shallow_links(
    entity: SGModel,
    default_serializer: SerializerFunctionWrapHandler,
    serialization_info: SerializationInfo,
) -> dict[str, Any]:
    """Serialize ``entity`` in full at the top level, or as a short link dictionary when nested inside another model.

    Args:
        entity: The model instance being serialized.
        default_serializer: Pydantic's built-in serializer for this model.
        serialization_info: Options from ``model_dump()`` such as ``mode``, ``include``, and ``exclude``.

    Returns:
        The serialized dictionary for ``entity``.
    """
    if _is_serializing_nested_entity.get():
        shallow_link_dict = _build_shallow_link_dict(entity)
        # Pydantic's public SerializationInfo and its internal serializer accept the same include/exclude structures,
        # but the internal type signature splits int and str keys into separate union branches.
        include_filter = cast(_FieldIncludeExcludeFilter, serialization_info.include)
        exclude_filter = cast(_FieldIncludeExcludeFilter, serialization_info.exclude)
        return _shallow_link_dict_serializer.to_python(
            shallow_link_dict,
            mode=serialization_info.mode,
            include=include_filter,
            exclude=exclude_filter,
        )

    context_reset_token = _is_serializing_nested_entity.set(True)
    try:
        # Before handing the root model to Pydantic's serializer, replace linked models with fresh shallow copies.
        # This prevents Pydantic's circular-reference check from failing on direct self-links (like a Task whose
        # ``parent`` points to itself) before our nested serializer runs and turns the link into a plain dict.
        entity_with_copied_links = _copy_model_with_fresh_link_copies(entity)
        return default_serializer(entity_with_copied_links)
    finally:
        _is_serializing_nested_entity.reset(context_reset_token)


def _build_shallow_link_dict(entity: SGModel) -> dict[str, Any]:
    """Build a Shotgun-style link dictionary for ``entity``, including ``name`` if a display field is available."""
    shallow_link_dict: dict[str, Any] = {
        "type": entity.__entity_type__,
        "id": entity.id,
    }
    for display_field_name in _DISPLAY_NAME_FIELDS:
        display_name = getattr(entity, display_field_name, None)
        if display_name is not None:
            shallow_link_dict["name"] = display_name
            break
    return shallow_link_dict


def _copy_model_with_fresh_link_copies(model: BaseModel) -> BaseModel:
    """Return a copy of ``model`` where every nested ``SGModel`` link is a distinct object copy.

    Preserves ``model_fields_set`` so ``model_dump(exclude_unset=True)`` keeps working accurately.
    """
    all_field_values = {field_name: getattr(model, field_name) for field_name in type(model).model_fields}
    if model.__pydantic_extra__:
        all_field_values.update(model.__pydantic_extra__)

    copied_field_values = {
        field_name: _copy_nested_entity_links(field_value) for field_name, field_value in all_field_values.items()
    }
    copied_model = model.model_copy(update=copied_field_values)
    copied_model.__pydantic_fields_set__ = model.model_fields_set.copy()
    return copied_model


def _copy_nested_entity_links(value: Any) -> Any:
    """Make a fresh shallow copy of any ``SGModel`` found inside ``value`` without walking into its own links."""
    from sg_model.model import SGModel

    if isinstance(value, SGModel):
        return value.model_copy()

    if isinstance(value, BaseModel):
        return _copy_model_with_fresh_link_copies(value)

    if isinstance(value, dict):
        return {dict_key: _copy_nested_entity_links(dict_value) for dict_key, dict_value in value.items()}

    if isinstance(value, list):
        return [_copy_nested_entity_links(list_item) for list_item in value]

    if isinstance(value, tuple):
        return tuple(_copy_nested_entity_links(tuple_item) for tuple_item in value)

    return value
