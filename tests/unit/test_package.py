"""Tests for the top-level ``sg_model`` package exports and metadata."""

import sg_model


def test_public_api_is_exported() -> None:
    expected_public_names = {
        "Filter",
        "FilterField",
        "Mapped",
        "SGModel",
        "SGModelError",
        "__version__",
        "batch",
        "batch_async",
        "mapped_field",
    }
    assert set(sg_model.__all__) == expected_public_names
    for exported_name in sg_model.__all__:
        assert hasattr(sg_model, exported_name)


def test_version_is_a_non_empty_string() -> None:
    assert isinstance(sg_model.__version__, str)
    assert sg_model.__version__


def test_sg_model_error_is_an_exception() -> None:
    assert issubclass(sg_model.SGModelError, Exception)
