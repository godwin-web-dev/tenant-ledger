import os
import tempfile
import pytest
from fastapi.testclient import TestClient

@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    # Import after setting DATABASE_URL so the app uses the isolated test database.
    import importlib
    import app.database as database
    import app.main as main
    database.engine.dispose()
    database.DATABASE_URL = f"sqlite:///{db_path}"
    database.engine = __import__("sqlalchemy").create_engine(database.DATABASE_URL, connect_args={"check_same_thread": False})
    database.SessionLocal.configure(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)
    main.engine = database.engine
    main.Base.metadata.create_all(bind=database.engine)
    with TestClient(main.app) as test_client:
        yield test_client
    database.Base.metadata.drop_all(bind=database.engine)
    database.engine.dispose()
