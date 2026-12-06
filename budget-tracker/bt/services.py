"""Слой логики: проверка данных и сценарии (ЛР 16, 20, 26, 28, 32)."""
import csv
import logging
import math
import sqlite3
from datetime import date, datetime, timedelta

from . import config, currency, db
from .config import EXPENSE, INCOME

ERROR_AMOUNT = "Введите корректную сумму"
ERROR_DATE_FORMAT = "Введите дату в формате ДД.ММ.ГГГГ"
ERROR_DATE_FUTURE = "Дата не может быть в будущем"
ERROR_ACCOUNT = "Счёт не найден"
ERROR_OP_NOT_FOUND = "Операция не найдена"
ERROR_DENIED = "Доступ запрещён"
ERROR_NAME = f"Название должно быть от {config.NAME_MIN_LENGTH} до {config.NAME_MAX_LENGTH} символов"
ERROR_CAT_TYPE = "Выберите тип категории"
ERROR_CAT_EXISTS = "Такая категория уже есть"
ERROR_CAT_NOT_FOUND = "Категория не найдена"
ERROR_CAT_USED = "Нельзя удалить категорию: она используется в операциях"
ERROR_ACCOUNT_HAS_OPS = "Нельзя удалить счёт: в нём есть операции"
ERROR_ACCOUNT_EXISTS = "Счёт с таким названием уже есть"
ERROR_CURRENCY = "Выберите валюту"
ERROR_RATES = "Не удалось получить курсы валют, используются сохранённые"
WARNING_NEAR = "Вы приближаетесь к лимиту"
WARNING_OVER = "Лимит по категории превышен"


def fail(error):
    return {"ok": False, "error": error}


# ---------- разбор ввода ----------
def parse_number(text, allow_zero=False):
    """Число из текста ('450', '450,50', '1 000') или None, если ввод неверный."""
    if text is None:
        return None
    text = str(text).replace("\u00a0", "").replace(" ", "").replace(",", ".")
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    if not math.isfinite(value) or value > config.MAX_AMOUNT:
        return None
    if value < 0 or (value == 0 and not allow_zero):
        return None
    return round(value, 2)


def parse_amount(amount_text):
    """Сумма операции: число строго больше нуля, иначе None (ЛР 26)."""
    return parse_number(amount_text)


def parse_date(text):
    """ДД.ММ.ГГГГ или ГГГГ-ММ-ДД -> 'ГГГГ-ММ-ДД'; None, если пусто или неверно."""
    text = (text or "").strip()
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def calc_new_balance(balance, amount, op_type):
    """Баланс после операции (пример из ЛР 21)."""
    if op_type == EXPENSE:
        return balance - amount
    return balance + amount


def owns_account(user_id, account):
    return account is not None and account["user_id"] == user_id


# ---------- операции ----------
def check_operation_input(user_id, op_type, account_id, category_id, op_date):
    """Проверяет категорию, счёт и дату; текст ошибки или None (ЛР 26)."""
    category = db.get_category(category_id)
    if category is None or category["type"] != op_type:
        return "Выберите категорию расходов" if op_type == EXPENSE else "Выберите категорию доходов"
    if not owns_account(user_id, db.get_account(account_id)):
        return ERROR_ACCOUNT
    if op_date > date.today().isoformat():
        return ERROR_DATE_FUTURE
    return None


def resolve_date(date_text):
    """Пустая дата = сегодня. Возвращает (дата ISO, ошибка)."""
    if not (date_text or "").strip():
        return date.today().isoformat(), None
    parsed = parse_date(date_text)
    return (parsed, None) if parsed else (None, ERROR_DATE_FORMAT)


def save_operation(account_id, category_id, amount, op_date, op_type, comment):
    """Сохраняет операцию; при сбое пишет в журнал и возвращает False (ЛР 20)."""
    try:
        db.add_operation(account_id, category_id, amount, op_date, op_type, comment)
    except sqlite3.Error as err:
        logging.error("Ошибка добавления операции: %s", err)
        return False
    return True


def limit_status(spent, limit_amount):
    """'ok', 'near' или 'over'."""
    if spent > limit_amount:
        return "over"
    if spent >= config.LIMIT_WARNING_SHARE * limit_amount:
        return "near"
    return "ok"


def get_limit_warning(user_id, category_id, month):
    """Текст предупреждения о лимите или None (ЛР 26; показ на экране — ЛР 32)."""
    limit = db.get_limit(user_id, category_id)
    if limit is None:
        return None
    status = limit_status(db.get_spent(user_id, category_id, month), limit["amount"])
    return {"over": WARNING_OVER, "near": WARNING_NEAR}.get(status)


def process_operation(user_id, op_type, account_id, category_id, amount_text, date_text, comment):
    """Сценарий «Добавление расхода/дохода»: проверка, сохранение, проверка лимита."""
    amount = parse_amount(amount_text)
    if amount is None:
        return fail(ERROR_AMOUNT)
    op_date, error = resolve_date(date_text)
    error = error or check_operation_input(user_id, op_type, account_id, category_id, op_date)
    if error:
        return fail(error)
    balance_before = db.get_account(account_id)["balance"]
    comment = (comment or "").strip()[:config.COMMENT_MAX_LENGTH]
    if not save_operation(account_id, category_id, amount, op_date, op_type, comment):
        return fail("Не удалось сохранить операцию")
    warning = details = None
    if op_type == EXPENSE:
        warning = get_limit_warning(user_id, category_id, op_date[:7])
        if warning:
            limit = db.get_limit(user_id, category_id)
            spent = db.get_spent(user_id, category_id, op_date[:7])
            details = f"Потрачено за месяц: {spent:.2f} ₽ из {limit['amount']:.2f} ₽"
    balance = round(calc_new_balance(balance_before, amount, op_type), 2)
    return {"ok": True, "balance": balance, "warning": warning, "details": details}


def process_expense(user_id, account_id, category_id, amount_text, date_text, comment):
    return process_operation(user_id, EXPENSE, account_id, category_id, amount_text, date_text, comment)


def process_income(user_id, account_id, category_id, amount_text, date_text, comment):
    return process_operation(user_id, INCOME, account_id, category_id, amount_text, date_text, comment)


def load_own_operation(user_id, op_id):
    """Операция пользователя или ошибка 'не найдена' / 'доступ запрещён' (BUG-003, BUG-005)."""
    operation = db.get_operation(op_id)
    if operation is None:
        return None, ERROR_OP_NOT_FOUND
    if operation["user_id"] != user_id:
        return None, ERROR_DENIED
    return operation, None


def update_operation_checked(user_id, op_id, category_id, amount_text, date_text, comment):
    """Изменение операции с проверкой владельца и суммы (BUG-002, 003, 005)."""
    operation, error = load_own_operation(user_id, op_id)
    if error:
        return fail(error)
    amount = parse_amount(amount_text)
    if amount is None:
        return fail(ERROR_AMOUNT)
    op_date, error = resolve_date(date_text)
    if error:
        return fail(error)
    category = db.get_category(category_id)
    if category is None or category["type"] != operation["op_type"]:
        return fail("Выберите категорию расходов" if operation["op_type"] == EXPENSE
                    else "Выберите категорию доходов")
    if op_date > date.today().isoformat():
        return fail(ERROR_DATE_FUTURE)
    comment = (comment or "").strip()[:config.COMMENT_MAX_LENGTH]
    try:
        db.update_operation(op_id, category_id, amount, op_date, comment)
    except sqlite3.Error as err:
        logging.error("Ошибка изменения операции: %s", err)
        return fail("Не удалось сохранить операцию")
    warning = None
    if operation["op_type"] == EXPENSE:
        warning = get_limit_warning(user_id, category_id, op_date[:7])
    return {"ok": True, "warning": warning}


def delete_operation_checked(user_id, op_id):
    _, error = load_own_operation(user_id, op_id)
    if error:
        return fail(error)
    db.delete_operation(op_id)
    return {"ok": True}


# ---------- счета ----------
def add_account_checked(user_id, name, cur, balance_text):
    name = (name or "").strip()
    if not config.NAME_MIN_LENGTH <= len(name) <= config.NAME_MAX_LENGTH:
        return fail(ERROR_NAME)
    if cur not in config.CURRENCIES:
        return fail(ERROR_CURRENCY)
    balance = 0.0 if not (balance_text or "").strip() else parse_number(balance_text, allow_zero=True)
    if balance is None:
        return fail("Введите корректный начальный баланс")
    try:
        db.add_account(user_id, name, cur, balance)
    except sqlite3.IntegrityError:
        return fail(ERROR_ACCOUNT_EXISTS)
    return {"ok": True}


def delete_account_checked(user_id, account_id):
    account = db.get_account(account_id)
    if account is None:
        return fail(ERROR_ACCOUNT)
    if account["user_id"] != user_id:
        return fail(ERROR_DENIED)
    if not db.delete_account(account_id):
        return fail(ERROR_ACCOUNT_HAS_OPS)
    return {"ok": True}


# ---------- категории (только администратор — проверка в auth.require_admin) ----------
def validate_category(name, cat_type, skip_id=None):
    """Возвращает (чистое название, ошибка)."""
    name = (name or "").strip()
    if len(name) < config.NAME_MIN_LENGTH or len(name) > config.NAME_MAX_LENGTH:
        return name, ERROR_NAME
    if cat_type not in (INCOME, EXPENSE):
        return name, ERROR_CAT_TYPE
    for cat in db.get_categories():
        if cat["id"] != skip_id and cat["name"].casefold() == name.casefold():
            return name, ERROR_CAT_EXISTS
    return name, None


def add_category_checked(name, cat_type):
    name, error = validate_category(name, cat_type)
    if error:
        return fail(error)
    try:
        db.add_category(name, cat_type)
    except sqlite3.IntegrityError:
        return fail(ERROR_CAT_EXISTS)
    return {"ok": True}


def rename_category_checked(category_id, name):
    category = db.get_category(category_id)
    if category is None:
        return fail(ERROR_CAT_NOT_FOUND)
    name, error = validate_category(name, category["type"], skip_id=category_id)
    if error:
        return fail(error)
    try:
        db.rename_category(category_id, name)
    except sqlite3.IntegrityError:
        return fail(ERROR_CAT_EXISTS)
    return {"ok": True}


def delete_category_checked(category_id):
    if db.get_category(category_id) is None:
        return fail(ERROR_CAT_NOT_FOUND)
    if not db.delete_category(category_id):
        return fail(ERROR_CAT_USED)
    return {"ok": True}


# ---------- лимиты ----------
def set_limit_checked(user_id, category_id, amount_text):
    amount = parse_amount(amount_text)
    if amount is None:
        return fail(ERROR_AMOUNT)
    category = db.get_category(category_id)
    if category is None or category["type"] != EXPENSE:
        return fail("Выберите категорию расходов")
    db.set_limit(user_id, category_id, amount)
    return {"ok": True}


def limits_overview(user_id, month=None):
    """Лимиты пользователя с расходом за месяц, долей и статусом."""
    month = month or date.today().isoformat()[:7]
    result = []
    for limit in db.get_limits(user_id):
        spent = db.get_spent(user_id, limit["category_id"], month)
        result.append({"category_id": limit["category_id"], "category": limit["category"],
                       "amount": limit["amount"], "spent": spent,
                       "share": spent / limit["amount"],
                       "status": limit_status(spent, limit["amount"])})
    return result


# ---------- статистика, суммы, экспорт ----------
PERIODS = ("Текущий месяц", "Прошлый месяц", "Текущий год", "Всё время", "Свой период")


def period_range(name, today=None):
    """(с, по) в ISO для именованного периода; (None, None) — без ограничений."""
    today = today or date.today()
    if name == "Текущий месяц":
        return today.replace(day=1).isoformat(), today.isoformat()
    if name == "Прошлый месяц":
        last_prev = today.replace(day=1) - timedelta(days=1)
        return last_prev.replace(day=1).isoformat(), last_prev.isoformat()
    if name == "Текущий год":
        return today.replace(month=1, day=1).isoformat(), today.isoformat()
    return None, None


def to_rub(amount, cur):
    return amount * db.get_rates().get(cur, 1.0)


def total_balance(user_id):
    """Сумма всех счетов пользователя в рублях."""
    rates = db.get_rates()
    return round(sum(a["balance"] * rates.get(a["currency"], 1.0) for a in db.get_accounts(user_id)), 2)


def get_statistics(user_id, date_from=None, date_to=None):
    """Доходы, расходы и разбивка по категориям за период, всё в рублях."""
    rates = db.get_rates()
    totals = {}
    for row in db.sum_by_category(user_id, date_from, date_to):
        key = (row["category"], row["op_type"])
        totals[key] = totals.get(key, 0) + row["total"] * rates.get(row["currency"], 1.0)
    income = round(sum(v for (_, t), v in totals.items() if t == INCOME), 2)
    expense = round(sum(v for (_, t), v in totals.items() if t == EXPENSE), 2)
    by_category = sorted(((c, t, round(v, 2)) for (c, t), v in totals.items()), key=lambda x: -x[2])
    return {"income": income, "expense": expense, "balance": round(income - expense, 2),
            "by_category": by_category}


def export_operations_csv(path, operations):
    """CSV с разделителем «;» и BOM, чтобы Excel правильно открыл кириллицу."""
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(["Дата", "Счёт", "Категория", "Тип", "Сумма", "Валюта", "Комментарий"])
        for o in operations:
            writer.writerow([o["op_date"], o["account"], o["category"], o["op_type"],
                             f"{o['amount']:.2f}".replace(".", ","), o["currency"], o["comment"] or ""])


def refresh_rates():
    """Обновляет курсы с сайта ЦБ; без сети остаются сохранённые (ЛР 5, 6)."""
    try:
        new_rates = currency.fetch_rates()
    except Exception as err:  # сеть, формат ответа — приложение не должно падать
        logging.error("Курсы валют: %s", err)
        return fail(ERROR_RATES)
    stamp = datetime.now().strftime("%d.%m.%Y %H:%M")
    for code, value in new_rates.items():
        db.set_rate(code, value, stamp)
    return {"ok": True, "updated": stamp}
