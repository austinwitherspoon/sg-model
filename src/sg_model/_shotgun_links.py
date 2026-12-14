"""Helpers for working with Shotgun entity link fields and values.

In Shotgun, a link to another entity is represented as a dictionary such as
``{"type": "Project", "id": 1, "name": "Big Buck Bunny"}``. In sg-model, users declare link fields using other
``SGModel`` classes (or unions and lists of them).

This module handles:

- Reading a model's type annotations to find which fields link to other models.
- Recognizing Shotgun link dictionaries and matching them to the right model class.
- Converting models (and nested lists or dictionaries containing models) back into Shotgun link dictionaries.
"""

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING, Annotated, Any, ForwardRef, Literal, get_args, get_origin

from sg_model.exceptions import SGModelError

if TYPE_CHECKING:
    from sg_model.model import SGModel

_PACKAGE_DIR = os.path.normcase(os.path.dirname(os.path.abspath(__file__)))
_LINKED_MODELS_CACHE: dict[type[SGModel], dict[str, list[type[SGModel]]]] = {}


def _find_caller_locals_outside_package() -> dict[str, Any]:
    """Return the local namespace of the first call frame outside the ``sg_model`` package."""
    frame = sys._getframe(1)
    while frame is not None:
        frame_dir = os.path.normcase(os.path.dirname(os.path.abspath(frame.f_code.co_filename)))
        if frame_dir != _PACKAGE_DIR:
            return dict(frame.f_locals)
        frame = frame.f_back
    return {}


def _rebuild_incomplete_model(model_class: type[SGModel], caller_locals: dict[str, Any]) -> None:
    """Rebuild ``model_class`` using the caller's local namespace if it still has unresolved forward references."""
    if model_class.__pydantic_complete__:
        return

    type.__setattr__(model_class, "_sg_filter_ready", False)
    try:
        model_class.model_rebuild(_types_namespace=caller_locals)
    finally:
        type.__setattr__(model_class, "_sg_filter_ready", True)


def find_linked_model_classes_by_field(
    model_class: type[SGModel], caller_locals: dict[str, Any] | None = None
) -> dict[str, list[type[SGModel]]]:
    """Find every field on ``model_class`` that links to one or more ``SGModel`` subclasses.

    The result is cached per model class so we only inspect a model's type annotations once.

    Args:
        model_class: The model class whose fields should be inspected.
        caller_locals: The query caller's local namespace, if captured before scheduling.

    Returns:
        A dictionary mapping each link field name to the list of ``SGModel`` subclasses it can hold.
    """
    if model_class in _LINKED_MODELS_CACHE:
        return _LINKED_MODELS_CACHE[model_class]

    if caller_locals is None:
        caller_locals = _find_caller_locals_outside_package()
    _rebuild_incomplete_model(model_class, caller_locals)

    # Type annotations can refer to models by string name, such as ``list["HumanUser"]``, when that model is defined
    # later in the file or function. We look up string names in the module where ``model_class`` was defined, any local
    # variables Pydantic saved at class definition time, and the caller's local namespace.
    module_globals = vars(sys.modules[model_class.__module__])
    parent_local_namespace = model_class.__pydantic_parent_namespace__ or {}
    type_lookup_namespace = {**module_globals, **parent_local_namespace, **caller_locals}

    linked_model_classes_by_field: dict[str, list[type[SGModel]]] = {}
    for field_name, field_info in model_class.model_fields.items():
        linked_model_classes = _extract_model_classes_from_type_hint(field_info.annotation, type_lookup_namespace)
        if linked_model_classes:
            linked_model_classes_by_field[field_name] = linked_model_classes
    _LINKED_MODELS_CACHE[model_class] = linked_model_classes_by_field
    return linked_model_classes_by_field


def _extract_model_classes_from_type_hint(
    type_hint: Any,
    type_lookup_namespace: dict[str, Any],
) -> list[type[SGModel]]:
    """Return every ``SGModel`` subclass mentioned in a field's type hint.

    Unions (like ``Shot | Sequence | None``) and lists (like ``list[HumanUser]``) are searched recursively.
    Dictionary types (like ``dict[str, Any]``) are intentionally skipped so a user can declare a link field as a
    ``dict`` when they want to keep Shotgun's raw link dictionary without loading the linked entity.

    Args:
        type_hint: The type annotation declared on a model field.
        type_lookup_namespace: Names available for resolving string type hints such as ``"HumanUser"``.

    Returns:
        The ``SGModel`` subclasses found inside ``type_hint``.

    Example:
        >>> from sg_model import SGModel
        >>> class Shot(SGModel):
        ...     code: str
        >>> class Sequence(SGModel):
        ...     code: str
        >>> _extract_model_classes_from_type_hint(list[Shot | Sequence] | None, {})
        [<class 'sg_model._shotgun_links.Shot'>, <class 'sg_model._shotgun_links.Sequence'>]
        >>> _extract_model_classes_from_type_hint(list["Shot"], {"Shot": Shot})
        [<class 'sg_model._shotgun_links.Shot'>]
        >>> _extract_model_classes_from_type_hint(dict[str, Shot], {})
        []
    """
    from sg_model.model import SGModel

    # Python wraps some string type annotations in a ForwardRef object; unwrap it to a plain string first.
    if isinstance(type_hint, ForwardRef):
        type_hint = type_hint.__forward_arg__
    if isinstance(type_hint, str):
        # Evaluate the string annotation in the model's namespace, the same way Python's typing.get_type_hints does.
        type_hint = eval(type_hint, type_lookup_namespace)

    # Generic types like ``list[Shot]`` or ``Shot | None`` have an origin (``list`` or ``Union``).
    # Plain classes like ``Shot`` or ``str`` have an origin of ``None``.
    generic_origin = get_origin(type_hint)
    if generic_origin is None:
        is_sg_model_subclass = isinstance(type_hint, type) and issubclass(type_hint, SGModel)
        return [type_hint] if is_sg_model_subclass else []

    if generic_origin is dict or generic_origin is Literal:
        return []

    if generic_origin is Annotated:
        return _extract_model_classes_from_type_hint(get_args(type_hint)[0], type_lookup_namespace)

    found_model_classes: list[type[SGModel]] = []
    for nested_type_argument in get_args(type_hint):
        found_model_classes.extend(_extract_model_classes_from_type_hint(nested_type_argument, type_lookup_namespace))
    return found_model_classes


def convert_to_shotgun_value(value: Any) -> Any:
    """Convert a Python value into the format ``shotgun_api3`` expects.

    Any ``SGModel`` instance (including ones nested inside lists, tuples, or dictionaries, such as query filters) is
    replaced with a Shotgun link dictionary: ``{"type": ..., "id": ...}``.

    Args:
        value: A field value or filter value to convert.

    Returns:
        The converted value ready to send to ``shotgun_api3``.

    Raises:
        SGModelError: If ``value`` contains a model that does not have an ``id`` yet.

    Example:
        >>> from sg_model import SGModel
        >>> class Project(SGModel):
        ...     name: str
        >>> convert_to_shotgun_value([["project", "is", Project(id=1, name="Big Buck Bunny")]])
        [['project', 'is', {'type': 'Project', 'id': 1}]]
    """
    from sg_model.model import SGModel

    if isinstance(value, SGModel):
        if value.id is None:
            raise SGModelError(
                f"It links to a {value.__entity_type__} that has no id yet. "
                f"Create the {value.__entity_type__} in Shotgun first."
            )
        return {"type": value.__entity_type__, "id": value.id}

    if isinstance(value, list):
        return [convert_to_shotgun_value(list_item) for list_item in value]

    if isinstance(value, tuple):
        return tuple(convert_to_shotgun_value(tuple_item) for tuple_item in value)

    if isinstance(value, dict):
        return {dict_key: convert_to_shotgun_value(dict_value) for dict_key, dict_value in value.items()}

    return value


def is_shotgun_link_dict(value: Any) -> bool:
    """Return ``True`` if ``value`` looks like a Shotgun entity link dictionary.

    Shotgun link dictionaries always contain at least ``"type"`` and ``"id"``, for example
    ``{"type": "Project", "id": 1, "name": "Big Buck Bunny"}``.
    """
    return isinstance(value, dict) and "type" in value and "id" in value


def extract_shotgun_link_dicts(field_value: Any) -> list[dict[str, Any]]:
    """Return every Shotgun link dictionary found in a field value.

    A link field in Shotgun can hold a single link dictionary, a list of link dictionaries, or ``None``.
    """
    candidate_items = field_value if isinstance(field_value, list) else [field_value]
    return [item for item in candidate_items if is_shotgun_link_dict(item)]


def find_matching_model_class_for_link(
    shotgun_link: dict[str, Any],
    candidate_model_classes: list[type[SGModel]],
) -> type[SGModel] | None:
    """Return the first model class whose Shotgun entity type matches ``shotgun_link["type"]``.

    Returns ``None`` if none of the candidate model classes match the link's entity type.
    """
    for model_class in candidate_model_classes:
        if model_class.__entity_type__ == shotgun_link["type"]:
            return model_class
    return None
