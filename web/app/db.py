import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase

url = os.environ.get("DATABASE_URL", "sqlite:///./notify.db")
if url.startswith("postgres://"):
    url = url.replace("postgres://", "postgresql+psycopg2://", 1)
elif url.startswith("postgresql://"):
    url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
engine = create_engine(url, pool_pre_ping=True)
Session = sessionmaker(bind=engine)
IS_PG = engine.dialect.name == "postgresql"


class Base(DeclarativeBase):
    pass
