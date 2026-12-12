import os
import tempfile

# Use a throwaway SQLite DB for tests; must be set before the app is imported.
_db_file = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["DATABASE_URL"] = f"sqlite:///{_db_file}"
os.environ["TELEGRAM_BOT_TOKEN"] = ""
os.environ["TELEGRAM_CHAT_ID"] = ""

import pytest  # noqa: E402
from app.config import get_settings  # noqa: E402

from app import models  # noqa: E402,F401
from app.database import Base, SessionLocal, engine  # noqa: E402

@pytest.fixture(autouse=True)
def legacy_tracker_default(monkeypatch):
    # Existing regressions describe the original K=0 baseline. New grace tests
    # exercise the production K=2 policy explicitly, including its exit estimator.
    monkeypatch.setattr(get_settings(), "tracker_grace_misses", 0)


@pytest.fixture()
def db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
