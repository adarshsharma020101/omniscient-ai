import pytest
from fastapi.testclient import TestClient

from manthan_api.api.app import create_app
from manthan_api.config import Settings
from manthan_api.db.core import Database
from manthan_api.demo.seed_extras import seed_extras
from manthan_api.demo.seed_users import seed_users
from manthan_api.demo.seed_world import seed_world

SECRET = "test-secret-" + "x" * 40


@pytest.fixture()
def settings(tmp_path):
    return Settings(db_path=str(tmp_path / "t.sqlite3"), blob_dir=str(tmp_path / "blobs"), jwt_secret=SECRET, profile="demo")


@pytest.fixture()
def db(settings):
    d = Database(settings.db_path, settings.blob_dir)
    d.migrate()
    yield d
    d.close()


@pytest.fixture()
def seeded(settings):
    """App + seeded DB. Seeding happens before the app opens it (same file)."""
    d = Database(settings.db_path, settings.blob_dir)
    d.migrate()
    seed_users(d)
    seed_world(d)
    seed_extras(d)
    d.close()
    app = create_app(settings)
    with TestClient(app) as client:
        yield client, app.state.db, settings


def login(client, email, password):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()
