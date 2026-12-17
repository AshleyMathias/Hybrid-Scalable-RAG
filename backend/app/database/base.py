"""SQLAlchemy declarative base. Tenant tables arrive in later migrations."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
