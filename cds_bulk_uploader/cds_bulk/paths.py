"""
Where the repository's own files are: the DataSpace lists, CDL's policy, and run folders.

They are found from this package's location, so `cds-bulk` works from any folder (workbooks
usually live outside the repository).
"""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
REFERENCE_FILE = REPO_ROOT / "dataspace" / "reference.json"
POLICY_FILE = REPO_ROOT / "dataspace" / "policy.yaml"
ENV_FILE = REPO_ROOT / ".env"
RUNS_DIR = REPO_ROOT / ".runs"
DEFAULT_STORE = RUNS_DIR / "ledger.db"
