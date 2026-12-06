"""Shared test fixtures backed only by per-run temporary SQLite databases."""
import os
from pathlib import Path
import tempfile
import uuid

_TEST_RUN_ID = uuid.uuid4().hex
_APP_TEST_DB_PATH = Path(tempfile.gettempdir()) / f"safescan-app-test-{_TEST_RUN_ID}.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_APP_TEST_DB_PATH}"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import app as fastapi_app
from app.db.base import Base
from app.api.deps import get_db
from app.models import User, Product, Ingredient, HazardIngredient, Scan, Result  # noqa: F401

TEST_DB_PATH = Path(tempfile.gettempdir()) / f"safescan-fixture-test-{_TEST_RUN_ID}.db"
TEST_DB_URL = f"sqlite:///{TEST_DB_PATH}"

engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False})
TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    db = TestingSession()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="session", autouse=True)
def setup_db():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)
    engine.dispose()
    TEST_DB_PATH.unlink(missing_ok=True)


@pytest.fixture()
def client():
    fastapi_app.dependency_overrides[get_db] = override_get_db
    with TestClient(fastapi_app) as c:
        yield c
    fastapi_app.dependency_overrides.clear()


@pytest.fixture()
def db_session():
    session = TestingSession()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
