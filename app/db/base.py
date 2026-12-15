"""Декларативная база SQLAlchemy для всех ORM-моделей."""

from __future__ import annotations

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

# Единые имена ограничений/индексов для безымянных объектов; у CHECK-ограничений
# имена заданы явно (ck_*), поэтому соглашение для "ck" не переопределяет их.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Базовый класс ORM-моделей."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
