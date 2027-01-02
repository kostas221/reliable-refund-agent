"""Database fixtures: one migrated template database per test session, and a fresh copy of it for every test.

The template's name is the session's own, so two sessions at once (the full suite and a planted-bug script, say)
never drop each other's template.

Without a reachable PostgreSQL (`docker compose up -d`) the database tests are skipped with a message; with
REQUIRE_DB=1, as in CI, a missing database is a failure instead.
"""

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy.exc import OperationalError

from refund_agent import db as database

TEMPLATE = f"refund_template_{uuid.uuid4().hex[:8]}"


@pytest.fixture(scope="session")
def template_db():
    try:
        database.create_database(TEMPLATE)
    except OperationalError:
        if os.environ.get("REQUIRE_DB") == "1":
            raise
        pytest.skip(
            f"PostgreSQL is not reachable on {database.HOST}:{database.PORT}; start it with `docker compose up -d` "
            "(REQUIRE_DB=1 turns this skip into a failure)"
        )
    database.migrate(TEMPLATE)
    yield TEMPLATE
    database.drop_database(TEMPLATE)


@pytest.fixture
def db(template_db):
    name = f"refund_test_{uuid.uuid4().hex[:12]}"
    database.create_database(name, template=template_db)
    engines = []

    def engine(role: str):
        created = database.engine(role, name)
        engines.append(created)
        return created

    yield engine
    for created in engines:
        created.dispose()
    database.drop_database(name)


@pytest.fixture
def require_run_archive():
    """Skip tests that read historical `runs/` traces on a fresh clone unless REQUIRE_RUNS=1 (as in CI)."""

    def check(*paths: Path) -> None:
        missing = [path for path in paths if not path.exists()]
        if not missing:
            return
        if os.environ.get("REQUIRE_RUNS") == "1":
            pytest.fail(f"Historical trace archive missing (REQUIRE_RUNS=1): {missing[0]}")
        pytest.skip(
            f"Historical trace archive not extracted ({missing[0].name}); see runs/README.md "
            "(REQUIRE_RUNS=1 turns this skip into a failure)"
        )

    return check
