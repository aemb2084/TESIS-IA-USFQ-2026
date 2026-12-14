"""TESIS-BUILD-BASE: the agent package imports and exposes the product version."""

from importlib.metadata import version

import plc_agent


def test_package_imports() -> None:
    assert plc_agent.__doc__


def test_version_is_read_from_the_package() -> None:
    assert plc_agent.__version__ == version("plc-agent")
