"""Typed, Pydantic-powered models for Autodesk ShotGrid / Flow Production Tracking (Shotgun).

Define your Shotgun entities as Python classes, then query and edit them through a ``shotgun_api3`` connection.

Example:
    >>> from sg_model import SGModel
    >>> class Shot(SGModel, entity_type="Shot"):
    ...     code: str
    >>> Shot(code="SH010").code
    'SH010'
"""

from importlib.metadata import version

from sg_model._batch_operations import batch, batch_async
from sg_model.exceptions import SGModelError
from sg_model.filtering import Filter, FilterField, Mapped, mapped_field
from sg_model.model import SGModel

__version__ = version("sg-model")

__all__ = [
    "Filter",
    "FilterField",
    "Mapped",
    "SGModel",
    "SGModelError",
    "__version__",
    "batch",
    "batch_async",
    "mapped_field",
]
