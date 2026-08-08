"""
Shared pytest fixtures for the Logger test suite.

Centralising these here means individual test files don't need to repeat the
setup boilerplate, and any change to the fixture (e.g. adding a new table to
init_db) only needs to be made in one place.
"""
import os
import sys

import pytest

# Make the project root importable so `import app` works from any working dir.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as logger_app


@pytest.fixture
def db_path(tmp_path):
    """Return the path to a fresh, isolated SQLite database for a single test."""
    return str(tmp_path / "test.db")


@pytest.fixture
def client(db_path):
    """Flask test client wired to an isolated, schema-initialised database."""
    logger_app.DB_PATH = db_path
    logger_app.init_db()
    logger_app.app.config["TESTING"] = True
    with logger_app.app.test_client() as c:
        yield c
