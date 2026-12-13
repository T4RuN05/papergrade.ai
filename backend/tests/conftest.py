"""Session-wide test bootstrap.

Guarantees that `pytest` can never read from or write to the production
Supabase project. The URL is resolved *before* any application module is
imported so `backend.app.config` picks it up from the environment.

Resolution order:
  1. `DATABASE_URL` already present in the environment (CI / shell override).
  2. `<repo>/.env.test` (gitignored local file created by
     `python -m backend.app.scripts.setup_test_db`).

If neither is present, or the URL points at the production project, the
session aborts with instructions instead of silently spending production egress.
"""

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# Project ref of the production Supabase instance. Any URL mentioning it is
# rejected, regardless of host form (direct, pooler, IPv4/IPv6).
PRODUCTION_PROJECT_REF = "smbbhvkymzpqdzsnfptu"
TEST_ENV_FILE = ROOT / ".env.test"


def _load_dotenv_file(path: Path) -> None:
    """Minimal .env parser that never overrides real environment variables."""
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _fail(message: str) -> None:
    sys.stderr.write("\n" + "=" * 78 + "\nTEST DATABASE NOT CONFIGURED\n" + "=" * 78 + "\n")
    sys.stderr.write(message.rstrip() + "\n")
    sys.stderr.write("=" * 78 + "\n\n")
    raise SystemExit(2)


if not os.environ.get("DATABASE_URL") and TEST_ENV_FILE.exists():
    _load_dotenv_file(TEST_ENV_FILE)

database_url = (os.environ.get("DATABASE_URL") or "").strip()

if not database_url:
    _fail(
        "No DATABASE_URL for the test run.\n\n"
        "Create the isolated test database first:\n"
        "    python -m backend.app.scripts.setup_test_db --help\n\n"
        "or copy .env.test.example to .env.test and fill in the test project URI.\n"
        "Tests refuse to run against production, so this is intentionally fatal."
    )

if PRODUCTION_PROJECT_REF in database_url:
    _fail(
        "DATABASE_URL points at the PRODUCTION Supabase project "
        f"({PRODUCTION_PROJECT_REF}).\n"
        "Refusing to run tests: they create institutes, users, uploads and\n"
        "evaluation rows and would bill real egress.\n\n"
        "Point DATABASE_URL at the test project (in .env.test) and retry."
    )

os.environ.setdefault("ENVIRONMENT", "test")
# Never let a test run pretend to be production for URL/flag defaults.
if os.environ.get("ENVIRONMENT", "").lower() == "production":
    os.environ["ENVIRONMENT"] = "test"


# ---------------------------------------------------------------------------
# Production-snapshot tests
# ---------------------------------------------------------------------------
# A handful of legacy regression suites assert against the *live* production
# institute (CATCH 25). Those rows do not exist in the isolated test database,
# and manufacturing them would misrepresent the check. They are marked
# `prod_fixture` and skipped unless the production institute is actually
# present in the configured database.
PRODUCTION_INSTITUTE_ID = "inst_e1eeda3473c3"


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "prod_fixture: requires the production institute snapshot; skipped on an isolated test DB",
    )


def _production_institute_present() -> bool:
    try:
        from backend.app.db.models import Institute
        from backend.app.db.session import get_session

        with get_session() as session:
            return session.get(Institute, PRODUCTION_INSTITUTE_ID) is not None
    except Exception:
        return False


def pytest_collection_modifyitems(config, items):
    marked = [item for item in items if item.get_closest_marker("prod_fixture")]
    if not marked or _production_institute_present():
        return
    skip = pytest.mark.skip(
        reason=(
            "Production institute snapshot (CATCH 25) is not present in this "
            "isolated test database; see backend/tests/README.md."
        )
    )
    for item in marked:
        item.add_marker(skip)
