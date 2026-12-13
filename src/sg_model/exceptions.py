"""Exceptions raised by sg-model.

Every exception the library raises on purpose inherits from :class:`SGModelError`, so callers can catch them all in
one place.

Example:
    >>> from sg_model import SGModelError
    >>> try:
    ...     raise SGModelError("Something went wrong")
    ... except SGModelError as error:
    ...     print(error)
    Something went wrong
"""


class SGModelError(Exception):
    """Base class for all sg-model errors."""
