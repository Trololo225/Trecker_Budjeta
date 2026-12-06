"""Вход, регистрация и роли (ЛР 19)."""
import sqlite3

from . import config, db, security

ERROR_LOGIN = "Неверный логин или пароль"
ERROR_DENIED = "Доступ запрещён"


class PermissionDenied(Exception):
    """Действие недоступно текущей роли."""


def check_login(login, password):
    """Возвращает пользователя (dict) или None."""
    row = db.get_user_by_login((login or "").strip())
    if row is None or not security.verify_password(password or "", row["password_hash"]):
        return None
    return dict(row)


def register_user(login, email, password):
    """Новый пользователь всегда получает роль user; admin выдаётся только вручную в базе."""
    login, email = (login or "").strip(), (email or "").strip()
    if not 3 <= len(login) <= 30:
        return {"ok": False, "error": "Логин должен быть от 3 до 30 символов"}
    if "@" not in email or "." not in email.split("@")[-1]:
        return {"ok": False, "error": "Введите корректный email"}
    if len(password or "") < 6:
        return {"ok": False, "error": "Пароль должен быть не короче 6 символов"}
    try:
        db.create_user(login, email, security.hash_password(password), config.ROLE_USER)
    except sqlite3.IntegrityError:
        return {"ok": False, "error": "Такой логин уже занят"}
    return {"ok": True}


def is_admin(user):
    return bool(user) and user["role"] == config.ROLE_ADMIN


def require_admin(user):
    """Проверка роли на «сервере», а не только в интерфейсе (ЛР 19)."""
    if not is_admin(user):
        raise PermissionDenied(ERROR_DENIED)
