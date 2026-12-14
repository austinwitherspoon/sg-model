"""Helpers for comparing two ``SGModel`` instances with ``==``.

When comparing two models, we compare all of their own field values normally. However, any linked ``SGModel`` inside
a field (including links inside lists, tuples, dictionaries, or nested Pydantic models) is compared only by its
Shotgun entity type and ``id``.

Comparing links by identity instead of walking into all of their fields prevents infinite loops when models link
back to each other (for example, a ``Project`` linking to a ``HumanUser`` whose projects list links back to that same
``Project``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

if TYPE_CHECKING:
    from sg_model.model import SGModel


def build_comparison_values_for_model(model: SGModel) -> dict[str, Any]:
    """Collect all field values on ``model`` with linked entities reduced to their Shotgun identity.

    Includes both declared model fields and any extra fields (if the model allows extra fields).

    Args:
        model: The model whose field values should be prepared for equality comparison.

    Returns:
        A dictionary of field names to comparison-safe values.
    """
    all_field_values = {field_name: getattr(model, field_name) for field_name in type(model).model_fields}
    if model.__pydantic_extra__:
        all_field_values.update(model.__pydantic_extra__)
    return {
        field_name: simplify_value_for_equality_comparison(field_value)
        for field_name, field_value in all_field_values.items()
    }


def simplify_value_for_equality_comparison(value: Any) -> Any:
    """Replace any nested ``SGModel`` links inside ``value`` with a ``(entity_type, id)`` tuple.

    Ordinary values (strings, numbers, dates, etc.) are returned unchanged. Containers (lists, tuples, dicts) and
    regular Pydantic ``BaseModel`` objects are walked so links nested inside them are also reduced to their identity.

    Args:
        value: A field value or nested container item to simplify for comparison.

    Returns:
        A comparison-safe representation of ``value``.
    """
    from sg_model.model import SGModel

    if isinstance(value, SGModel):
        return (value.__entity_type__, value.id)

    if isinstance(value, BaseModel):
        nested_field_values = {field_name: getattr(value, field_name) for field_name in type(value).model_fields}
        if value.__pydantic_extra__:
            nested_field_values.update(value.__pydantic_extra__)
        return (type(value), simplify_value_for_equality_comparison(nested_field_values))

    if isinstance(value, dict):
        return {dict_key: simplify_value_for_equality_comparison(dict_value) for dict_key, dict_value in value.items()}

    if isinstance(value, list):
        return [simplify_value_for_equality_comparison(list_item) for list_item in value]

    if isinstance(value, tuple):
        return tuple(simplify_value_for_equality_comparison(tuple_item) for tuple_item in value)

    return value
