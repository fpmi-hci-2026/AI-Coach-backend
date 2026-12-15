"""Зависимости FastAPI: текущий пользователь и проверка роли администратора."""

from __future__ import annotations

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import decode_access_token
from app.db.session import get_db
from app.models import User

INVALID_CREDENTIALS_DETAIL = "Не удалось проверить учетные данные (Токен недействителен)"
FORBIDDEN_DETAIL = "Доступ запрещён"

# auto_error=False позволяет вернуть единый detail контракта вместо "Not authenticated".
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/users/login", auto_error=False)


def _invalid_credentials() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=INVALID_CREDENTIALS_DETAIL,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    token: str | None = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Извлекает пользователя из JWT Bearer-токена.

    Отсутствующий, битый или просроченный токен, а также токен удалённого
    пользователя дают 401 с единым ``detail`` из контракта.
    """
    if not token:
        raise _invalid_credentials()
    email = decode_access_token(token)
    if email is None:
        raise _invalid_credentials()
    user = db.scalar(select(User).where(func.lower(User.email) == email.lower()))
    if user is None:
        raise _invalid_credentials()
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    """Пропускает только администратора; иначе 403 ``Доступ запрещён``."""
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=FORBIDDEN_DETAIL,
        )
    return user
