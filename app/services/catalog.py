"""Бизнес-логика справочников и каталога упражнений."""

from __future__ import annotations

from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Equipment, Exercise, Injury
from app.schemas.catalog import FormData

ALLOWED_LEVELS: tuple[str, ...] = ("Beginner", "Intermediate", "Expert")
SortOption = Literal["title_asc", "title_desc", "id_asc", "id_desc"]


class CatalogEmptyError(RuntimeError):
    """В таблице exercises нет данных (датасет не импортирован)."""


def escape_like(value: str) -> str:
    """Экранирует спецсимволы LIKE (``\\``, ``%``, ``_``) для буквального поиска."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def get_form_data(session: Session) -> FormData:
    """Собирает справочники для анкеты/фильтров из БД."""
    muscles = sorted(session.scalars(select(Exercise.body_part).distinct()).all())
    types = sorted(session.scalars(select(Exercise.type).distinct()).all())
    if not muscles or not types:
        raise CatalogEmptyError()
    equipment = list(session.scalars(select(Equipment.name).order_by(Equipment.id)).all())
    injuries = list(session.scalars(select(Injury.name).order_by(Injury.id)).all())
    return FormData(
        muscles=muscles,
        equipment=equipment,
        injuries=injuries,
        levels=list(ALLOWED_LEVELS),
        types=types,
    )


def search_exercises(
    session: Session,
    *,
    q: str | None = None,
    body_part: str | None = None,
    equipment: str | None = None,
    level: str | None = None,
    type_: str | None = None,
    sort: SortOption | None = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[Exercise], int]:
    """Ищет упражнения по подстроке названия и точным фильтрам.

    Возвращает (элементы страницы, общее количество подходящих записей).
    Без ``sort`` сохраняется прежний порядок — по возрастанию ``id``.
    """
    filters = []
    if q is not None:
        cleaned = q.strip()
        if cleaned:
            pattern = f"%{escape_like(cleaned)}%"
            filters.append(Exercise.title.ilike(pattern, escape="\\"))
    if body_part:
        filters.append(Exercise.body_part == body_part)
    if equipment:
        filters.append(Exercise.equipment == equipment)
    if level:
        filters.append(Exercise.level == level)
    if type_:
        filters.append(Exercise.type == type_)

    if sort is None or sort == "id_asc":
        order_by = (Exercise.id.asc(),)
    elif sort == "id_desc":
        order_by = (Exercise.id.desc(),)
    elif sort == "title_asc":
        order_by = (func.lower(Exercise.title).asc(), Exercise.id.asc())
    elif sort == "title_desc":
        order_by = (func.lower(Exercise.title).desc(), Exercise.id.asc())
    else:
        raise ValueError(f"Unsupported sort option: {sort!r}")

    total = (
        session.scalar(select(func.count()).select_from(Exercise).where(*filters)) or 0
    )
    stmt = (
        select(Exercise)
        .where(*filters)
        .order_by(*order_by)
        .offset(skip)
        .limit(limit)
    )
    items = list(session.scalars(stmt).all())
    return items, int(total)


def get_exercise(session: Session, exercise_id: int) -> Exercise | None:
    """Возвращает упражнение по id или None."""
    return session.get(Exercise, exercise_id)


def build_content_range(resource: str, skip: int, count: int, total: int) -> str:
    """Формирует заголовок Content-Range вида ``exercises 0-49/2909``.

    Если страница пуста (нет результатов или skip за пределами выборки),
    диапазон обозначается ``*``: ``exercises */2909``.
    """
    if count > 0:
        return f"{resource} {skip}-{skip + count - 1}/{total}"
    return f"{resource} */{total}"
