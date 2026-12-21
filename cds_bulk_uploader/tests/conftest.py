from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"
# The example snapshot the tests are written against (placeholder ids, DataSpace's real
# licence names). dataspace/reference.json becomes a live DataSpace's lists after a refresh,
# and those change with DataSpace.
EXAMPLE_REFERENCE = FIXTURES / "dataspace" / "reference.json"
