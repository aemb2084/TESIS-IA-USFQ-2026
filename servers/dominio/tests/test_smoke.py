"""TESIS-BUILD-BASE: the domain package imports and pytest finds its tests."""

import mcp_dominio


def test_package_imports() -> None:
    assert mcp_dominio.__doc__
