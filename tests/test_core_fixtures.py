import importlib.util
from pathlib import Path

FIXTURES = Path(__file__).parent.parent / "crates" / "pf-fastwork-core" / "tests" / "fixtures"


def test_the_file_hash_fixture_of_the_rust_core_is_what_stock_computes_today():
    spec = importlib.util.spec_from_file_location("stock_file_hashes", FIXTURES / "stock_file_hashes.py")
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    assert generator.render() == (FIXTURES / "stock_file_hashes.txt").read_text()
