"""Smoke test — proves the suite, the import path, and the config all work.

Delete this once real tests exist (it is listed in TODO.md). Until then it is what
makes a red PR gate mean something on day one instead of "no tests collected".
"""

import d2r_tools


def test_package_imports():
    assert d2r_tools.__name__ == "d2r_tools"


def test_version_is_declared():
    # Catches the common generated-project break: pyproject says the package lives
    # somewhere the import path does not actually reach.
    assert isinstance(d2r_tools.__version__, str)
    assert d2r_tools.__version__
