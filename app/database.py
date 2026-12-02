import os

from sqlalchemy import URL, create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings

def database_url() -> URL | str:
    if not (host := os.getenv("DATABASE_HOST")):
        return settings.database_url
    return URL.create(
        "mysql+pymysql",
        host=host,
        username=os.environ["DATABASE_USER"],
        password=os.environ["DATABASE_PASSWORD"],
        database=os.environ["DATABASE_NAME"],
    )


engine = create_engine(
    database_url(),
    echo=False,
    pool_pre_ping=True,
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)


class Base(DeclarativeBase):
    pass
