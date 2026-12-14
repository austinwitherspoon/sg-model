"""Build Shotgun filters from model field expressions.

Example:
    >>> from sg_model import Mapped, SGModel
    >>> class Shot(SGModel):
    ...     code: Mapped[str]
    >>> expression = (Shot.code == "SH010") | (Shot.code == "SH020")
    >>> expression.to_shotgun()
    {'filter_operator': 'any', 'filters': [['code', 'is', 'SH010'], ['code', 'is', 'SH020']]}
"""

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, Generic, Literal, TypeVar, cast, overload

from pydantic import BaseModel, Field

T = TypeVar("T")


class _FilterModelMetaclass(type(BaseModel)):
    """Provide query fields for Pydantic fields when accessed on a model class."""

    def __new__(mcs, name: str, bases: tuple[type, ...], namespace: dict[str, Any], **kwargs: Any) -> type:
        """Enable query fields only after Pydantic has collected the model's fields."""
        cls = super().__new__(mcs, name, bases, namespace, **kwargs)
        # ty cannot infer the dynamically selected Pydantic metaclass's return type.
        cls._sg_filter_ready = True  # ty: ignore[missing-attribute]
        return cls

    def __getattr__(cls, name: str) -> object:
        """Return a query field for a declared field, otherwise defer to Pydantic."""
        namespace = vars(cls)
        if (
            not name.startswith("_")
            and namespace.get("_sg_filter_ready", False)
            and (name in type.__getattribute__(cls, "model_fields"))
        ):
            if not namespace.get("__pydantic_complete__", False):
                type.__setattr__(cls, "_sg_filter_ready", False)
                try:
                    type.__getattribute__(cls, "model_rebuild")(_parent_namespace_depth=3)
                finally:
                    type.__setattr__(cls, "_sg_filter_ready", True)
            return FilterField(name)
        # ty cannot infer the dynamically selected Pydantic metaclass's __getattr__.
        return super().__getattr__(name)  # ty: ignore[missing-attribute] # pyright: ignore[reportAttributeAccessIssue]


class Filter:
    """A Shotgun filter expression, combined with ``&`` and ``|``.

    Example:
        >>> from sg_model.filtering import FilterField
        >>> (FilterField("code") == "SH010").to_shotgun()
        ['code', 'is', 'SH010']
    """

    def __init__(self, value: list[object] | dict[str, object]) -> None:
        """Store a Shotgun condition or group."""
        self._value = value

    def __and__(self, other: "Filter") -> "Filter":
        """Combine two expressions using Shotgun's ``all`` operator."""
        if not isinstance(other, Filter):
            return NotImplemented
        return Filter({"filter_operator": "all", "filters": [self.to_shotgun(), other.to_shotgun()]})

    def __or__(self, other: "Filter") -> "Filter":
        """Combine two expressions using Shotgun's ``any`` operator."""
        if not isinstance(other, Filter):
            return NotImplemented
        return Filter({"filter_operator": "any", "filters": [self.to_shotgun(), other.to_shotgun()]})

    def __bool__(self) -> bool:
        """Reject Python boolean operators, which cannot build expressions."""
        raise TypeError("Filter expressions cannot be used with 'and' or 'or'; use '&' or '|' instead.")

    def to_shotgun(self) -> list[object] | dict[str, object]:
        """Return the equivalent vanilla Shotgun condition or filter group."""
        return self._value


class FilterField:
    """A Shotgun field used to create filter conditions.

    Use :meth:`op` for any Shotgun relation, including relations without a named convenience method.

    Example:
        >>> FilterField("sg_cut_in").between(1001, 1100).to_shotgun()
        ['sg_cut_in', 'between', 1001, 1100]
    """

    def __init__(self, name: str) -> None:
        """Store the Shotgun field name or dot-notation path."""
        self.name = name

    def op(self, relation: str, *values: object) -> Filter:
        """Build a condition using any Shotgun relation and its positional arguments.

        Args:
            relation: A Shotgun filter operator, such as ``"in_last"``.
            *values: The arguments for that operator, such as ``1, "DAY"``.

        Returns:
            A filter condition accepted by :meth:`sg_model.SGModel.find`.

        Example:
            >>> FilterField("created_at").op("in_last", 1, "DAY").to_shotgun()
            ['created_at', 'in_last', 1, 'DAY']
        """
        return Filter([self.name, relation, *values])

    # Shotgun expression equality intentionally returns a filter rather than a Python boolean.
    def __eq__(self, value: object) -> Filter:  # ty: ignore[incompatible-method-override]
        """Match a field value using Shotgun's ``is`` relation."""
        return self.op("is", value)

    # Shotgun expression inequality intentionally returns a filter rather than a Python boolean.
    def __ne__(self, value: object) -> Filter:  # ty: ignore[incompatible-method-override]
        """Exclude a field value using Shotgun's ``is_not`` relation."""
        return self.op("is_not", value)

    def __lt__(self, value: object) -> Filter:
        """Match values less than the supplied value."""
        return self.op("less_than", value)

    def __gt__(self, value: object) -> Filter:
        """Match values greater than the supplied value."""
        return self.op("greater_than", value)

    def __le__(self, value: object) -> Filter:
        """Match values less than or equal to the supplied value."""
        return (self < value) | (self == value)

    def __ge__(self, value: object) -> Filter:
        """Match values greater than or equal to the supplied value."""
        return (self > value) | (self == value)

    def in_(self, values: Sequence[object]) -> Filter:
        """Match any of the supplied values."""
        if isinstance(values, (str, bytes)):
            raise TypeError("Pass a sequence of values to in_(), not a string.")
        return self.op("in", list(values))

    def not_in(self, values: Sequence[object]) -> Filter:
        """Exclude all of the supplied values."""
        if isinstance(values, (str, bytes)):
            raise TypeError("Pass a sequence of values to not_in(), not a string.")
        return self.op("not_in", list(values))

    def between(self, lower: object, upper: object) -> Filter:
        """Match values within the supplied bounds."""
        return self.op("between", lower, upper)

    def not_between(self, lower: object, upper: object) -> Filter:
        """Match values outside the supplied bounds."""
        return self.op("not_between", lower, upper)

    def contains(self, value: object) -> Filter:
        """Match values containing the supplied value."""
        return self.op("contains", value)

    def not_contains(self, value: object) -> Filter:
        """Match values not containing the supplied value."""
        return self.op("not_contains", value)

    def starts_with(self, value: str) -> Filter:
        """Match text starting with the supplied value."""
        return self.op("starts_with", value)

    def ends_with(self, value: str) -> Filter:
        """Match text ending with the supplied value."""
        return self.op("ends_with", value)

    def in_last(self, count: int, unit: Literal["HOUR", "DAY", "WEEK", "MONTH", "YEAR"]) -> Filter:
        """Match dates within the past count of units."""
        return self.op("in_last", count, unit)

    def not_in_last(self, count: int, unit: Literal["HOUR", "DAY", "WEEK", "MONTH", "YEAR"]) -> Filter:
        """Exclude dates within the past count of units."""
        return self.op("not_in_last", count, unit)

    def in_next(self, count: int, unit: Literal["HOUR", "DAY", "WEEK", "MONTH", "YEAR"]) -> Filter:
        """Match dates within the next count of units."""
        return self.op("in_next", count, unit)

    def not_in_next(self, count: int, unit: Literal["HOUR", "DAY", "WEEK", "MONTH", "YEAR"]) -> Filter:
        """Exclude dates within the next count of units."""
        return self.op("not_in_next", count, unit)

    def in_calendar_day(self, offset: int) -> Filter:
        """Match the calendar day at the supplied offset."""
        return self.op("in_calendar_day", offset)

    def in_calendar_week(self, offset: int) -> Filter:
        """Match the calendar week at the supplied offset."""
        return self.op("in_calendar_week", offset)

    def in_calendar_month(self, offset: int) -> Filter:
        """Match the calendar month at the supplied offset."""
        return self.op("in_calendar_month", offset)

    def in_calendar_year(self, offset: int) -> Filter:
        """Match the calendar year at the supplied offset."""
        return self.op("in_calendar_year", offset)

    def type_is(self, entity_type: str | None) -> Filter:
        """Match a linked entity's type."""
        return self.op("type_is", entity_type)

    def type_is_not(self, entity_type: str | None) -> Filter:
        """Exclude a linked entity's type."""
        return self.op("type_is_not", entity_type)

    def name_contains(self, value: str) -> Filter:
        """Match a linked entity name containing the supplied text."""
        return self.op("name_contains", value)

    def name_not_contains(self, value: str) -> Filter:
        """Match a linked entity name not containing the supplied text."""
        return self.op("name_not_contains", value)

    def name_is(self, value: str) -> Filter:
        """Match a linked entity name exactly."""
        return self.op("name_is", value)

    def name_starts_with(self, value: str) -> Filter:
        """Match a linked entity name starting with the supplied text."""
        return self.op("name_starts_with", value)

    def name_ends_with(self, value: str) -> Filter:
        """Match a linked entity name ending with the supplied text."""
        return self.op("name_ends_with", value)


if TYPE_CHECKING:

    class Mapped(Generic[T]):
        """Annotate a field that supports typed class-level filtering."""

        @overload
        def __get__(self, instance: None, owner: type) -> FilterField: ...

        @overload
        def __get__(self, instance: object, owner: type) -> T: ...

        def __get__(self, instance: object | None, owner: type) -> FilterField | T:
            """Expose a filter field on classes and its value on instances."""
            raise NotImplementedError

        def __set__(self, instance: object, value: T) -> None:
            """Allow assignments of the declared value type."""
            raise NotImplementedError

else:

    class Mapped:
        """Keep the Pydantic field type unchanged at runtime."""

        def __class_getitem__(cls, item: object) -> object:
            """Return the underlying annotation for Pydantic."""
            return item


@overload
def mapped_field(*, default: T, **kwargs: Any) -> Mapped[T]: ...


@overload
def mapped_field(*, default_factory: Callable[[], T], **kwargs: Any) -> Mapped[T]: ...


@overload
def mapped_field(**kwargs: Any) -> Mapped[Any]: ...


def mapped_field(*, default: Any = ..., default_factory: Callable[[], Any] | None = None, **kwargs: Any) -> Mapped[Any]:
    """Define a default for a :class:`Mapped` field using Pydantic's ``Field``.

    Args:
        default: Default field value. Do not combine with ``default_factory``.
        default_factory: Callable that creates the default value.
        **kwargs: Additional arguments forwarded to Pydantic's ``Field``.

    Returns:
        A field definition understood by Pydantic and static type checkers.

    Example:
        >>> from sg_model import SGModel
        >>> class Shot(SGModel):
        ...     code: Mapped[str]
        ...     sg_cut_in: Mapped[int | None] = mapped_field(default=None)
        >>> Shot(code="SH010").sg_cut_in is None
        True
    """
    if default_factory is None:
        field = Field(default=default, **kwargs)
    else:
        if default is not ...:
            raise TypeError("Cannot specify both default and default_factory.")
        field = Field(default_factory=default_factory, **kwargs)
    # Pydantic consumes FieldInfo at class creation; Mapped describes the resulting descriptor to type checkers.
    return cast("Mapped[Any]", field)
