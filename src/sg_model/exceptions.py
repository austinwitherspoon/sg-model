"""Exceptions raised by sg-model.

Every error that sg-model raises on purpose inherits from :class:`SGModelError`, so you can catch all library errors
with a single ``except SGModelError`` block.

Example:
    >>> from sg_model import SGModelError
    >>> try:
    ...     raise SGModelError("Something went wrong")
    ... except SGModelError as error:
    ...     print(error)
    Something went wrong
"""


class SGModelError(Exception):
    """Base exception for all errors raised by sg-model."""
