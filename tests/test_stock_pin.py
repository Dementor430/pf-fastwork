import hashlib
import importlib.metadata
import importlib.util
import pathlib

import pytest

from stock_pin import PINNED_MODULES, PINNED_VERSION

DEPENDED_ON = [
    "pirateface._internal.http",
    "pirateface.seed.hub",
    "pirateface.seed.hybrid",
    "pirateface.seed.proofs",
    "pirateface.work.build",
    "pirateface.work.checkpoint",
    "pirateface.work.resumable_hash",
    "pirateface.work.source",
]


def test_installed_pirateface_is_the_pinned_version():
    installed = importlib.metadata.version("pirateface")
    assert installed == PINNED_VERSION, (
        f"the golden suite is validated against pirateface {PINNED_VERSION} but {installed} is installed; "
        "re-validate every golden against the new stock release before moving the pin in tests/stock_pin.py"
    )


def test_every_depended_on_module_is_pinned():
    assert sorted(PINNED_MODULES) == DEPENDED_ON


@pytest.mark.parametrize("module", DEPENDED_ON)
def test_stock_module_source_is_unchanged(module):
    source_file = pathlib.Path(importlib.util.find_spec(module).origin)
    actual = hashlib.sha256(source_file.read_bytes()).hexdigest()
    assert actual == PINNED_MODULES.get(module), (
        f"{module} differs from the pirateface {PINNED_VERSION} source the golden suite was validated against "
        f"(sha256 {actual}, pinned {PINNED_MODULES.get(module)}); upstream changed it or the install is modified. "
        "Diff it against the pinned release, re-validate the goldens, then update tests/stock_pin.py"
    )
