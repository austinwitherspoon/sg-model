"""The :class:`Session` class, which connects sg-model to a Shotgun site.

Example:
    Connect with a script user::

        from sg_model import Session

        session = Session(
            "https://yourstudio.shotgrid.autodesk.com",
            script_name="my_tool",
            api_key="...",
        )

    Or wrap a connection you already have, e.g. from Toolkit::

        session = Session.from_connection(sgtk.platform.current_engine().shotgun)
"""

from typing import Any

from shotgun_api3.shotgun import Shotgun
from typing_extensions import Self


class Session:
    """A connection to a Shotgun site, used to query and edit :class:`~sg_model.SGModel` entities.

    Args:
        base_url: The URL of your Shotgun site, e.g. ``"https://yourstudio.shotgrid.autodesk.com"``.
        script_name: The name of the API script to authenticate as.
        api_key: The API key of that script.
        **shotgun_kwargs: Any other arguments accepted by :class:`shotgun_api3.Shotgun`, such as ``login`` and
            ``password`` or ``http_proxy``.

    Example:
        >>> session = Session(  # doctest: +SKIP
        ...     "https://yourstudio.shotgrid.autodesk.com",
        ...     script_name="my_tool",
        ...     api_key="...",
        ... )
    """

    def __init__(
        self,
        base_url: str,
        script_name: str | None = None,
        api_key: str | None = None,
        **shotgun_kwargs: Any,
    ) -> None:
        """Connect to a Shotgun site."""
        self._connection = Shotgun(base_url, script_name=script_name, api_key=api_key, **shotgun_kwargs)

    @classmethod
    def from_connection(cls, connection: Shotgun) -> Self:
        """Create a session from an existing ``shotgun_api3.Shotgun`` connection.

        Use this when you already have a connection, for example from Toolkit.

        Args:
            connection: The connection to use.

        Returns:
            A session that sends all requests through ``connection``.

        Example:
            >>> from shotgun_api3.shotgun import Shotgun
            >>> sg = Shotgun("https://yourstudio.shotgrid.autodesk.com", "my_tool", "...")  # doctest: +SKIP
            >>> session = Session.from_connection(sg)  # doctest: +SKIP
        """
        session = cls.__new__(cls)
        session._connection = connection
        return session

    @property
    def connection(self) -> Shotgun:
        """The underlying ``shotgun_api3.Shotgun`` connection.

        Use it to reach any ``shotgun_api3`` functionality sg-model does not cover yet.

        Example:
            >>> session.connection.info()  # doctest: +SKIP
        """
        return self._connection
