from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from .config import get_settings
from .models import Base


def make_session_factory(url: str | None = None):
    url = url or get_settings().database_url
    kwargs = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    engine = create_engine(url, **kwargs)
    # M1 uses create_all; Alembic migrations arrive once the schema stabilises (M5).
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)
