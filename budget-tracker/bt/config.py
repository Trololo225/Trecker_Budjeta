"""Настройки и константы приложения."""
import logging
import os
import sys

APP_NAME = "BudgetTracker"
EXPENSE = "Расход"
INCOME = "Доход"
ROLE_USER = "user"
ROLE_ADMIN = "admin"
CURRENCIES = ("RUB", "USD", "EUR")
CURRENCY_SIGNS = {"RUB": "₽", "USD": "$", "EUR": "€"}
LIMIT_WARNING_SHARE = 0.8      # с 80 % лимита показываем «приближаетесь»
COMMENT_MAX_LENGTH = 200       # ЛР 23: комментарий обрезается до 200 символов
NAME_MIN_LENGTH = 2            # ЛР 28: название от 2 до 30 символов
NAME_MAX_LENGTH = 30
MAX_AMOUNT = 1_000_000_000


def data_dir():
    """Папка рядом с exe (или с main.py); если нет прав записи — профиль пользователя."""
    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if os.access(base, os.W_OK):
        return base
    fallback = os.path.join(os.path.expanduser("~"), APP_NAME)
    os.makedirs(fallback, exist_ok=True)
    return fallback


def resource_path(relative):
    """Путь к ресурсу: внутри собранного exe (PyInstaller) или рядом с исходниками."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, relative)


DB_PATH = os.environ.get("BUDGET_DB") or os.path.join(data_dir(), "budget.db")
LOG_PATH = os.path.join(data_dir(), "app.log")


def setup_logging():
    """Ошибки пишутся в app.log (ЛР 20)."""
    handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.ERROR)
    root.addHandler(handler)
