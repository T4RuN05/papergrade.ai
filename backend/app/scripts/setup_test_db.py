"""Prepare the isolated test database.

Reads `DATABASE_URL` from the environment or `<repo>/.env.test`, refuses the
production project, creates the schema from the current ORM models (stamped at
Alembic head), then seeds the bootstrap admin/user plus the `TEST INSTITUTE`
fixture set that the integration tests rely on.

Usage (from the repo root):
    python -m backend.app.scripts.setup_test_db            # create schema + seed
    python -m backend.app.scripts.setup_test_db --reset    # wipe public schema first
    python -m backend.app.scripts.setup_test_db --check    # validate URL only
    python -m backend.app.scripts.setup_test_db --status   # show tables / revision
"""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TEST_ENV_FILE = ROOT / ".env.test"
PRODUCTION_PROJECT_REF = "smbbhvkymzpqdzsnfptu"


def _load_dotenv_file(path: Path) -> None:
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _resolve_url() -> str:
    if not os.environ.get("DATABASE_URL") and TEST_ENV_FILE.exists():
        _load_dotenv_file(TEST_ENV_FILE)
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if not url:
        sys.exit(
            "No DATABASE_URL. Set it in .env.test (see .env.test.example) or in the shell."
        )
    if PRODUCTION_PROJECT_REF in url:
        sys.exit(
            "Refusing to run: DATABASE_URL points at the production Supabase project "
            f"({PRODUCTION_PROJECT_REF})."
        )
    return url


def _driver_url(url: str) -> str:
    """Force the psycopg2 driver the application uses (SQLAlchemy 2.1 defaults to psycopg3)."""
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg2://", 1)
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg2://", 1)
    return url


def _describe(url: str) -> str:
    # Never print credentials.
    scheme, _, rest = url.partition("://")
    userinfo, _, hostpart = rest.rpartition("@")
    user = userinfo.split(":", 1)[0] if userinfo else ""
    host, _, db = hostpart.partition("/")
    return f"{scheme}://{user}:***@{host}/{db.split('?')[0]}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare the isolated test database.")
    parser.add_argument("--reset", action="store_true", help="Drop and recreate the public schema first.")
    parser.add_argument("--check", action="store_true", help="Only validate that the URL is not production.")
    parser.add_argument("--status", action="store_true", help="Print the Alembic revision and table count.")
    parser.add_argument("--no-seed", action="store_true", help="Skip the bootstrap admin seed.")
    args = parser.parse_args()

    url = _resolve_url()
    print(f"[test-db] target: {_describe(url)}")

    if args.check:
        print("[test-db] OK: not the production project.")
        return

    # Import only after the URL is resolved so config/session pick it up.
    from sqlalchemy import create_engine, inspect, text
    from alembic import command
    from alembic.config import Config

    if args.reset:
        engine = create_engine(_driver_url(url))
        with engine.begin() as conn:
            conn.execute(text("drop schema if exists public cascade"))
            conn.execute(text("create schema public"))
        engine.dispose()
        print("[test-db] public schema reset.")

    # The baseline migration runs Base.metadata.create_all, which needs pgvector
    # present up front (production had it installed out-of-band).
    ext_engine = create_engine(_driver_url(url))
    with ext_engine.begin() as conn:
        conn.execute(text("create extension if not exists vector"))
    ext_engine.dispose()

    if args.status:
        engine = create_engine(_driver_url(url))
        with engine.connect() as conn:
            try:
                rev = conn.execute(text("select version_num from alembic_version")).scalar()
            except Exception:
                rev = None
            tables = inspect(conn).get_table_names()
        print(f"[test-db] revision: {rev or 'none'}")
        print(f"[test-db] tables:   {len(tables)}")
        engine.dispose()
        return

    alembic_cfg = Config(str(ROOT / "backend" / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(ROOT / "backend" / "alembic"))
    os.chdir(ROOT)

    # The Alembic baseline (`85a071db2e8b`) is a full `Base.metadata.create_all`
    # snapshot, so replaying 1..N from an empty schema duplicates columns that
    # the baseline already created. Build the schema from the current models
    # instead (this is also what production's first boot did) and stamp head so
    # future `alembic upgrade` runs have a consistent starting revision.
    import backend.app.db.models  # noqa: F401  (register all tables on Base)
    from backend.app.db.base import Base

    schema_engine = create_engine(_driver_url(url))
    Base.metadata.create_all(bind=schema_engine)
    schema_engine.dispose()
    command.stamp(alembic_cfg, "head")
    print("[test-db] schema created from models; alembic stamped head.")

    if not args.no_seed:
        from backend.app.scripts.seed_bootstrap import seed_bootstrap_defaults
        from backend.app.scripts.seed_test_fixtures import seed_test_fixtures

        seed_bootstrap_defaults()
        seed_test_fixtures()
        print(
            "[test-db] bootstrap + TEST INSTITUTE fixtures complete "
            f"(admin: {os.getenv('DEFAULT_ADMIN_EMAIL', 'admin@papergrade.ai')})."
        )

    print("[test-db] ready. Run: python -m pytest backend/tests -q")


if __name__ == "__main__":
    main()
