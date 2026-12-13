# Sessions

A {class}`~sg_model.Session` is your connection to a Shotgun site.

## Connecting with a script user

```python
from sg_model import Session

session = Session(
    "https://yourstudio.shotgrid.autodesk.com",
    script_name="my_tool",
    api_key="...",
)
```

Any other argument accepted by `shotgun_api3.Shotgun` can be passed too, such as `login` and `password`, or
`http_proxy`.

## Using an existing connection

If you already have a `shotgun_api3.Shotgun` connection, for example from Toolkit, wrap it with
{meth}`~sg_model.Session.from_connection`:

```python
import sgtk

engine = sgtk.platform.current_engine()
session = Session.from_connection(engine.shotgun)
```

## Using `shotgun_api3` directly

{attr}`Session.connection <sg_model.Session.connection>` gives you the underlying `shotgun_api3.Shotgun` connection,
for anything sg-model does not cover yet:

```python
session.connection.upload_thumbnail("Shot", 1234, "/path/to/thumbnail.jpg")
```
