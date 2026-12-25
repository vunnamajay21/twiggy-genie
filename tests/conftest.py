"""Shared test setup. Tests use their own database, never your development one."""

import os

import psycopg
import pytest

HOST = os.environ.get("TEST_DATABASE_HOST", "localhost:5432")
SERVER = f"postgresql://twiggy:twiggy@{HOST}"
# Tests run in parallel, and each worker gets its own database.
DATABASE = f"twiggy_test_{os.environ.get('PYTEST_XDIST_WORKER', 'main')}"
# Must be set before anything from app/ is imported.
os.environ["DATABASE_URL"] = f"{SERVER}/{DATABASE}"
os.environ["JWT_SECRET"] = "test-secret-that-is-long-enough-for-hs256"


@pytest.fixture(scope="session", autouse=True)
def database():
    with psycopg.connect(f"{SERVER}/twiggy", autocommit=True) as connection:
        connection.execute(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)")
        connection.execute(f"CREATE DATABASE {DATABASE}")

    from sqlmodel import Session

    from app.db import create_tables, engine
    from app.seed import seed

    create_tables()
    with Session(engine) as session:
        seed(session)
    yield
    engine.dispose()
    with psycopg.connect(f"{SERVER}/twiggy", autocommit=True) as connection:
        connection.execute(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)")


@pytest.fixture
def session():
    from sqlmodel import Session

    from app.db import engine

    with Session(engine) as session:
        yield session


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        yield client


@pytest.fixture
def log_in_as(client):
    """Create a test user with this profile and return their request headers."""

    def log_in(diet="nonveg", allergens=(), city="Bengaluru", budget=None):
        profile = {"diet": diet, "allergens": list(allergens), "city": city, "budget": budget}
        token = client.post("/api/eval/token", json=profile).json()["token"]
        return {"Authorization": f"Bearer {token}"}

    return log_in
