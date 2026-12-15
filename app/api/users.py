"""Эндпоинты аутентификации, профиля и восстановления доступа."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.rate_limit import rate_limit_users
from app.core.security import create_access_token
from app.db.session import get_db
from app.models import User
from app.schemas.users import (
    MessageResponse,
    PasswordResetConfirm,
    PasswordResetRequest,
    ProfileUpdate,
    Token,
    UserCreate,
    UserOut,
)
from app.services.users import (
    InvalidCredentialsError,
    InvalidResetTokenError,
    UnknownReferenceError,
    UserAlreadyExistsError,
    authenticate_user,
    confirm_password_reset,
    register_user,
    request_password_reset,
    to_user_out,
    update_user_profile,
)

router = APIRouter(
    prefix="/api/users",
    tags=["Auth"],
    dependencies=[Depends(rate_limit_users)],
)

PASSWORD_RESET_REQUESTED_DETAIL = "Если аккаунт существует, письмо отправлено"
PASSWORD_RESET_SUCCESS_DETAIL = "Пароль обновлён"


@router.post(
    "/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    operation_id="registerUser",
    summary="Регистрация пользователя",
)
def register(payload: UserCreate, db: Session = Depends(get_db)) -> UserOut:
    """Создаёт пользователя с ролью ``user`` и bcrypt-хешем пароля."""
    try:
        user = register_user(db, payload)
    except UserAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    return to_user_out(user)


@router.post(
    "/login",
    response_model=Token,
    operation_id="loginUser",
    summary="Вход и выдача JWT",
)
def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
) -> Token:
    """Проверяет form-urlencoded ``username`` (email) и ``password``."""
    try:
        user = authenticate_user(db, form_data.username, form_data.password)
    except InvalidCredentialsError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    return Token(access_token=create_access_token(user.email), token_type="bearer")


@router.get(
    "/me",
    response_model=UserOut,
    operation_id="getCurrentUser",
    summary="Профиль текущего пользователя",
)
def get_me(current_user: User = Depends(get_current_user)) -> UserOut:
    """Возвращает профиль, инвентарь и ограничения текущего пользователя."""
    return to_user_out(current_user)


@router.put(
    "/me/profile",
    response_model=UserOut,
    operation_id="updateProfile",
    summary="Обновить профиль (уровень, инвентарь, ограничения)",
)
def update_profile(
    payload: ProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserOut:
    """Частичное обновление профиля текущего пользователя."""
    try:
        user = update_user_profile(db, current_user, payload)
    except UnknownReferenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    return to_user_out(user)


@router.post(
    "/password-reset",
    response_model=MessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="requestPasswordReset",
    summary="Запрос восстановления доступа",
)
def password_reset(
    payload: PasswordResetRequest,
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Всегда отвечает 202 и не раскрывает существование аккаунта."""
    request_password_reset(db, str(payload.email))
    return MessageResponse(detail=PASSWORD_RESET_REQUESTED_DETAIL)


@router.post(
    "/password-reset/confirm",
    response_model=MessageResponse,
    operation_id="confirmPasswordReset",
    summary="Подтверждение сброса пароля",
)
def password_reset_confirm(
    payload: PasswordResetConfirm,
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Меняет пароль по одноразовому токену (TTL 30 минут)."""
    try:
        confirm_password_reset(db, payload.token, payload.new_password)
    except InvalidResetTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    return MessageResponse(detail=PASSWORD_RESET_SUCCESS_DETAIL)
