# Backend tests

Tests must never touch the production Supabase project. A test run creates
institutes, users, uploads and graded rows, and every one of those bytes is
billed egress.

## One-time setup

1. Copy the template and fill in the **test** project's database URI:

   ```powershell
   Copy-Item .env.test.example .env.test
   ```

   `.env.test` is gitignored. Use the Session pooler URI from the test
   project's Connect panel.

2. Create the schema and seed the bootstrap admin:

   ```powershell
   python -m backend.app.scripts.setup_test_db --reset
   ```

   This refuses any URL containing the production project ref, enables
   `pgvector`, creates the schema from the current ORM models (which includes
   migrations production has not received yet), stamps Alembic at head, and
   seeds `admin@papergrade.ai`.

## Running

```powershell
python -m pytest backend/tests -q
```

`backend/tests/conftest.py` loads `.env.test` before the app is imported and
exits with status 2 if the URL is missing or points at production. There is no
override: use a separate project or a local Postgres.

## Useful commands

```powershell
python -m backend.app.scripts.setup_test_db --check    # just validate the URL
python -m backend.app.scripts.setup_test_db --status   # tables + alembic revision
python -m backend.app.scripts.setup_test_db --reset    # wipe and rebuild
```

## Notes

- The Alembic baseline (`85a071db2e8b`) is a full `create_all` snapshot, so
  replaying migrations from an empty schema duplicates columns. The setup
  script builds from models and stamps head instead.
- The setup script also seeds the `TEST INSTITUTE` fixture set
  (`inst_test_institute`, branch `br_28c2a5dfe193`, batch
  `batch_test_bvi_seed`, student `usr_test_bvi_001`, and one published
  `POSL Test` result). The seed is idempotent and reconciles changed fields,
  so re-running `setup_test_db` repairs drifted fixtures.
- Tests marked `prod_fixture` assert against the live production institute
  (`inst_e1eeda3473c3`, CATCH 25). They are skipped automatically when that
  snapshot is absent, which it is in this isolated database.
- Playwright load tests refuse known production backends; pass
  `--allow-production-writes` only when that spend is intentional.
