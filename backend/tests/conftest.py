<<<<<<< HEAD
"""Shared test fixtures backed only by per-run temporary SQLite databases."""
import os
from pathlib import Path
import tempfile
import uuid

_TEST_RUN_ID = uuid.uuid4().hex
_APP_TEST_DB_PATH = Path(tempfile.gettempdir()) / f"safescan-app-test-{_TEST_RUN_ID}.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_APP_TEST_DB_PATH}"
=======
"""Shared fixtures with an isolated, fail-closed SQLite test database."""
import faulthandler
import os
from pathlib import Path
import signal
import tempfile
import threading
from urllib.parse import unquote, urlparse
>>>>>>> origin/main

import pytest


<<<<<<< HEAD
TEST_DB_PATH = Path(tempfile.gettempdir()) / f"safescan-fixture-test-{_TEST_RUN_ID}.db"
TEST_DB_URL = f"sqlite:///{TEST_DB_PATH}"
=======
BACKEND_DIR = Path(__file__).resolve().parents[1]
_SENSITIVE_KEYS = ("OPENROUTER_API_KEY", "TAVILY_API_KEY", "SERPER_API_KEY")
_LOCAL_DB_HOSTS = {"", "localhost", "127.0.0.1", "::1"}
_TEST_TIMEOUT_SECONDS = 90
>>>>>>> origin/main


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw_line in path.read_text(errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("\"'")
    return values


def _database_location(value: str) -> tuple[str, str]:
    if not value:
        return "<unset>", "<unset>"
    if value.startswith("sqlite:"):
        parsed = urlparse(value)
        return "local/SQLite", unquote(parsed.path.rsplit("/", 1)[-1] or ":memory:")
    parsed = urlparse(value)
    host = parsed.hostname or "<unknown>"
    database = unquote(parsed.path.lstrip("/").split("?", 1)[0]) or "<unknown>"
    return host, database


def _validate_source_database(source: str, value: str) -> None:
    if not value or value.startswith("sqlite:"):
        return
    host, database = _database_location(value)
    if host.casefold() not in _LOCAL_DB_HOSTS:
        pytest.exit(
            f"Refusing to run tests: {source} DATABASE_URL host={host} database={database} is not local/SQLite.",
            returncode=2,
        )


_env_file_values = _read_env_file(BACKEND_DIR / ".env")
_shell_database_url = os.environ.get("DATABASE_URL", "")
_file_database_url = _env_file_values.get("DATABASE_URL", "")
_validate_source_database("shell", _shell_database_url)
_validate_source_database("backend/.env", _file_database_url)

# Print only masked connection metadata and whether API keys are present. Never
# expose credentials or secret values in pytest output.
for _source, _values in (
    ("shell", os.environ),
    ("backend/.env", _env_file_values),
):
    _host, _database = _database_location(_values.get("DATABASE_URL", ""))
    print(
        f"pytest DB safety [{_source}]: host={_host} database={_database}; "
        f"APP_ENV={_values.get('APP_ENV', '<unset>')}"
    )
    print(
        f"pytest API keys [{_source}]: "
        + ", ".join(f"{key}={'set' if _values.get(key) else 'unset'}" for key in _SENSITIVE_KEYS)
    )

_temp_db_dir = Path(tempfile.mkdtemp(prefix="safescan-tests-"))
_test_database_path = _temp_db_dir / "test.sqlite3"
os.environ["DATABASE_URL"] = f"sqlite:///{_test_database_path}"
os.environ["APP_ENV"] = "development"
for _key in _SENSITIVE_KEYS:
    os.environ[_key] = ""

_effective_host, _effective_database = _database_location(os.environ["DATABASE_URL"])
if _effective_host != "local/SQLite":
    pytest.exit("Refusing to run tests: effective test database is not SQLite.", returncode=2)
print(
    f"pytest effective DB: host={_effective_host} database={_effective_database}; "
    "APP_ENV=development; external API keys=cleared"
)

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.main import app as fastapi_app  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.api.deps import get_db  # noqa: E402
from app.models import User, Product, Ingredient, HazardIngredient, Scan, Result  # noqa: E402,F401


TEST_DB_URL = os.environ["DATABASE_URL"]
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
    # The application engine is configured from the forced SQLite URL above.
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)
    engine.dispose()
<<<<<<< HEAD
    TEST_DB_PATH.unlink(missing_ok=True)
=======


@pytest.fixture(autouse=True)
def clean_db_between_tests(setup_db):
    """Keep persistent test records from changing later name-search outcomes."""
    with engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(table.delete())
    yield
>>>>>>> origin/main


@pytest.fixture()
def client():
    fastapi_app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(fastapi_app) as test_client:
            yield test_client
    finally:
        fastapi_app.dependency_overrides.clear()


@pytest.fixture()
def db_session():
    session = TestingSession()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item):
    """Bound setup, test call, and teardown; dump blocked stacks before failing."""
    supports_alarm = hasattr(signal, "setitimer") and threading.current_thread() is threading.main_thread()
    previous_handler = None
    if supports_alarm:
        previous_handler = signal.getsignal(signal.SIGALRM)

        def _timeout_handler(_signum, _frame):
            raise TimeoutError(
                f"Test exceeded the {_TEST_TIMEOUT_SECONDS}s per-test timeout: {item.nodeid}"
            )

        signal.signal(signal.SIGALRM, _timeout_handler)
        signal.setitimer(signal.ITIMER_REAL, _TEST_TIMEOUT_SECONDS)
    faulthandler.dump_traceback_later(_TEST_TIMEOUT_SECONDS - 5, repeat=False)
    try:
        yield
    finally:
        faulthandler.cancel_dump_traceback_later()
        if supports_alarm:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous_handler)
