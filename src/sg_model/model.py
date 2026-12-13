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

from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict


class SGModel(BaseModel):
    """Base class for all Shotgun entity models.

    Subclass it once per entity type, and declare the fields you want to work with as annotated attributes. Pass the
    Shotgun entity type as the ``entity_type`` class argument. If you leave it out, a subclass of another model keeps
    its parent's entity type, and a direct subclass of ``SGModel`` uses its class name, so ``class Shot(SGModel)``
    maps to the ``Shot`` entity.

    Every model has an ``id``, which is ``None`` until the entity exists in Shotgun.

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

    id: int | None = None
    """The Shotgun ID of the entity, or ``None`` if it has not been created yet."""

    def __init_subclass__(cls, entity_type: str | None = None, **kwargs: Any) -> None:
        """Record which Shotgun entity type a subclass maps to.

        Args:
            entity_type: The Shotgun entity type, e.g. ``"Shot"``. Defaults to the parent model's entity type, or
                the class name for direct subclasses of ``SGModel``.
            **kwargs: Passed through to Pydantic.
        """
        super().__init_subclass__(**kwargs)
        cls.__entity_type__ = entity_type or cls.__entity_type__ or cls.__name__
