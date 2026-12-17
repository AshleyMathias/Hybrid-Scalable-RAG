"""SQLAlchemy declarative base. Table modules register themselves on import."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
