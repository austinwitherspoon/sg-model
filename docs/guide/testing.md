# Testing your code

You can test code that uses sg-model without a real Shotgun site by using
[fake-sg](https://github.com/austinwitherspoon/fake-sg), a local Shotgun server for tests. Your code talks to it
through the normal `shotgun_api3` client, just like a real site, so what passes against fake-sg behaves the same way
in production.

```bash
pip install fake-sg
```

## A pytest fixture

`start_server()` with no arguments starts a fresh, empty site with Shotgun's standard schema, in memory. It has one
API script, `fake-sg`, with the key `secret`. Starting a server is fast, so each test can have its own:

```python
import pytest
from fake_sg import start_server

from sg_model import Session


@pytest.fixture
def session() -> Session:
    port = start_server()
    return Session(f"http://127.0.0.1:{port}", script_name="fake-sg", api_key="secret")
```

Every test that uses `session` starts with an empty site, so tests don't affect each other:

```python
from my_tools.models import Shot  # your sg-model models


def test_shot_round_trip(session: Session) -> None:
    project = session.connection.create("Project", {"name": "Test Project"})
    session.connection.create("Shot", {"code": "SH010", "project": project})

    data = session.connection.find_one("Shot", [["code", "is", "SH010"]], ["code"])
    assert Shot.model_validate(data).code == "SH010"
```

## Using your studio's schema

If your models use custom entities or fields (`sg_vendor`, `CustomEntity01`, ...), clone your site's schema into a
SQLite file once and start the server from it. `in_memory=True` gives each test its own copy, so the file is never
changed:

```python
from fake_sg import clone_schema, start_server

# Once, against your real site:
clone_schema("https://yourstudio.shotgrid.autodesk.com", "tests/schema.sqlite", script_name="my_tool", api_key="...")

# In your fixture:
port = start_server("tests/schema.sqlite", in_memory=True)
```

See the [fake-sg README](https://github.com/austinwitherspoon/fake-sg) for more options, such as copying records
and checking credentials.
