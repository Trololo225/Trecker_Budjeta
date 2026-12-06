"""Слой базы данных SQLite (ЛР 14–17, 20, 25)."""
import sqlite3
from contextlib import contextmanager
from datetime import date

from . import config, security

DB_PATH = config.DB_PATH
EXPENSE, INCOME = config.EXPENSE, config.INCOME

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    login TEXT UNIQUE NOT NULL,
    email TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin'))
);
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    balance REAL NOT NULL DEFAULT 0,
    currency TEXT NOT NULL DEFAULT 'RUB' CHECK (currency IN ('RUB', 'USD', 'EUR')),
    UNIQUE (user_id, name),
    FOREIGN KEY (user_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('Доход', 'Расход'))
);
CREATE TABLE IF NOT EXISTS operations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL,
    category_id INTEGER NOT NULL,
    amount REAL NOT NULL CHECK (amount > 0),
    op_date TEXT NOT NULL,
    op_type TEXT NOT NULL CHECK (op_type IN ('Доход', 'Расход')),
    comment TEXT,
    is_deleted INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (account_id) REFERENCES accounts(id),
    FOREIGN KEY (category_id) REFERENCES categories(id)
);
CREATE TABLE IF NOT EXISTS limits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    category_id INTEGER NOT NULL,
    amount REAL NOT NULL CHECK (amount > 0),
    period TEXT NOT NULL DEFAULT 'Месяц',
    UNIQUE (user_id, category_id),
    FOREIGN KEY (user_id) REFERENCES users(id),
    FOREIGN KEY (category_id) REFERENCES categories(id)
);
CREATE TABLE IF NOT EXISTS rates (
    currency TEXT PRIMARY KEY,
    rate_rub REAL NOT NULL,
    updated TEXT NOT NULL
);
"""

DEFAULT_RATES = {"RUB": 1.0, "USD": 90.0, "EUR": 100.0}
EXPENSE_CATEGORIES = ("Продукты", "Транспорт", "Развлечения", "Жильё",
                      "Здоровье", "Связь", "Одежда", "Другое")
INCOME_CATEGORIES = ("Зарплата", "Стипендия", "Подработка", "Подарки")


def get_connection():
    """Новое соединение; внешние ключи в SQLite надо включать каждый раз (ЛР 15)."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def connection():
    """commit при успехе, rollback при ошибке и close всегда (исправление ЛР 20)."""
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(seed=True):
    """Создаёт таблицы; при первом запуске добавляет справочники и демо-данные."""
    with connection() as conn:
        conn.executescript(SCHEMA)
        for code, rate in DEFAULT_RATES.items():
            conn.execute("INSERT OR IGNORE INTO rates (currency, rate_rub, updated) VALUES (?, ?, ?)",
                         (code, rate, "по умолчанию"))
    if seed and not get_users():
        seed_demo()


def seed_demo():
    """Тестовые данные из ЛР 14 и 19: admin, user_01, user_02, категории, операции."""
    admin = create_user("admin", "admin@mail.ru", security.hash_password("admin123"), config.ROLE_ADMIN)
    user1 = create_user("user_01", "user01@mail.ru", security.hash_password("user123"))
    create_user("user_02", "user02@mail.ru", security.hash_password("user123"))
    for name in EXPENSE_CATEGORIES:
        add_category(name, EXPENSE)
    for name in INCOME_CATEGORIES:
        add_category(name, INCOME)
    card = add_account(user1, "Основная карта", "RUB", 0)
    add_account(user1, "Наличные", "RUB", 3000)
    add_account(admin, "Карта администратора", "RUB", 0)
    today = date.today()
    first = today.replace(day=1).isoformat()
    cat = {c["name"]: c["id"] for c in get_categories()}
    add_operation(card, cat["Зарплата"], 30000, first, INCOME, "Стипендия и подработка")
    add_operation(card, cat["Транспорт"], 120, first, EXPENSE, "Проезд в метро")
    add_operation(card, cat["Продукты"], 450, today.isoformat(), EXPENSE, "Покупки в магазине")
    set_limit(user1, cat["Продукты"], 8000)
    set_limit(user1, cat["Транспорт"], 3000)


# ---------- пользователи ----------
def create_user(login, email, password_hash, role=config.ROLE_USER):
    with connection() as conn:
        cur = conn.execute("INSERT INTO users (login, email, password_hash, role) VALUES (?, ?, ?, ?)",
                           (login, email, password_hash, role))
        return cur.lastrowid


def get_user_by_login(login):
    with connection() as conn:
        return conn.execute("SELECT * FROM users WHERE login = ?", (login,)).fetchone()


def get_user(user_id):
    with connection() as conn:
        return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def get_users():
    with connection() as conn:
        return conn.execute("SELECT id, login, email, role FROM users ORDER BY id").fetchall()


# ---------- счета ----------
def add_account(user_id, name, currency, balance=0.0):
    with connection() as conn:
        cur = conn.execute("INSERT INTO accounts (user_id, name, balance, currency) VALUES (?, ?, ?, ?)",
                           (user_id, name, balance, currency))
        return cur.lastrowid


def get_accounts(user_id):
    with connection() as conn:
        return conn.execute("SELECT id, name, balance, currency FROM accounts WHERE user_id = ? ORDER BY id",
                            (user_id,)).fetchall()


def get_account(account_id):
    with connection() as conn:
        return conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()


def delete_account(account_id):
    """False, если в счёте есть операции (внешний ключ не даёт удалить, ЛР 17)."""
    try:
        with connection() as conn:
            conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
        return True
    except sqlite3.IntegrityError:
        return False


# ---------- категории ----------
def add_category(name, cat_type):
    with connection() as conn:
        cur = conn.execute("INSERT INTO categories (name, type) VALUES (?, ?)", (name, cat_type))
        return cur.lastrowid


def get_categories(cat_type=None):
    with connection() as conn:
        if cat_type:
            return conn.execute("SELECT * FROM categories WHERE type = ? ORDER BY name", (cat_type,)).fetchall()
        return conn.execute("SELECT * FROM categories ORDER BY type DESC, name").fetchall()


def get_category(category_id):
    with connection() as conn:
        return conn.execute("SELECT * FROM categories WHERE id = ?", (category_id,)).fetchone()


def rename_category(category_id, name):
    with connection() as conn:
        conn.execute("UPDATE categories SET name = ? WHERE id = ?", (name, category_id))


def delete_category(category_id):
    """Удаляет категорию вместе с её лимитами; False, если она есть в операциях (ЛР 25)."""
    try:
        with connection() as conn:
            conn.execute("DELETE FROM limits WHERE category_id = ?", (category_id,))
            conn.execute("DELETE FROM categories WHERE id = ?", (category_id,))
        return True
    except sqlite3.IntegrityError:
        return False


# ---------- операции ----------
def add_operation(account_id, category_id, amount, op_date, op_type, comment=""):
    """Операция и пересчёт баланса — в одной транзакции (ЛР 16)."""
    delta = -amount if op_type == EXPENSE else amount
    with connection() as conn:
        cur = conn.execute("INSERT INTO operations (account_id, category_id, amount, op_date, op_type, comment) "
                           "VALUES (?, ?, ?, ?, ?, ?)",
                           (account_id, category_id, amount, op_date, op_type, comment))
        conn.execute("UPDATE accounts SET balance = ROUND(balance + ?, 2) WHERE id = ?", (delta, account_id))
        return cur.lastrowid


def get_operation(op_id):
    """Неудалённая операция вместе с user_id владельца (для проверки прав); None, если нет."""
    with connection() as conn:
        return conn.execute("SELECT o.*, a.user_id FROM operations o JOIN accounts a ON a.id = o.account_id "
                            "WHERE o.id = ? AND o.is_deleted = 0", (op_id,)).fetchone()


def update_operation(op_id, category_id, amount, op_date, comment):
    """Меняет операцию и сдвигает баланс на разницу сумм (ЛР 17)."""
    with connection() as conn:
        old = conn.execute("SELECT * FROM operations WHERE id = ? AND is_deleted = 0", (op_id,)).fetchone()
        if old is None:
            return False
        sign = -1 if old["op_type"] == EXPENSE else 1
        conn.execute("UPDATE operations SET category_id = ?, amount = ?, op_date = ?, comment = ? WHERE id = ?",
                     (category_id, amount, op_date, comment, op_id))
        conn.execute("UPDATE accounts SET balance = ROUND(balance + ?, 2) WHERE id = ?",
                     (sign * (amount - old["amount"]), old["account_id"]))
        return True


def delete_operation(op_id):
    """Мягкое удаление: строка остаётся, сумма возвращается на баланс (ЛР 17)."""
    with connection() as conn:
        old = conn.execute("SELECT * FROM operations WHERE id = ? AND is_deleted = 0", (op_id,)).fetchone()
        if old is None:
            return False
        sign = 1 if old["op_type"] == EXPENSE else -1
        conn.execute("UPDATE operations SET is_deleted = 1 WHERE id = ?", (op_id,))
        conn.execute("UPDATE accounts SET balance = ROUND(balance + ?, 2) WHERE id = ?",
                     (sign * old["amount"], old["account_id"]))
        return True


def get_operations(user_id, account_id=None, op_type=None, date_from=None, date_to=None):
    """Операции пользователя (новые сверху) с названиями счёта и категории."""
    sql = ("SELECT o.id, o.op_date, a.name AS account, a.currency, c.name AS category, "
           "o.op_type, o.amount, o.comment, o.account_id, o.category_id "
           "FROM operations o JOIN accounts a ON a.id = o.account_id "
           "JOIN categories c ON c.id = o.category_id "
           "WHERE a.user_id = ? AND o.is_deleted = 0")
    params = [user_id]
    if account_id:
        sql += " AND o.account_id = ?"
        params.append(account_id)
    if op_type:
        sql += " AND o.op_type = ?"
        params.append(op_type)
    if date_from:
        sql += " AND o.op_date >= ?"
        params.append(date_from)
    if date_to:
        sql += " AND o.op_date <= ?"
        params.append(date_to)
    sql += " ORDER BY o.op_date DESC, o.id DESC"
    with connection() as conn:
        return conn.execute(sql, params).fetchall()


# ---------- лимиты ----------
def set_limit(user_id, category_id, amount):
    with connection() as conn:
        conn.execute("INSERT INTO limits (user_id, category_id, amount) VALUES (?, ?, ?) "
                     "ON CONFLICT (user_id, category_id) DO UPDATE SET amount = excluded.amount",
                     (user_id, category_id, amount))


def get_limit(user_id, category_id):
    with connection() as conn:
        return conn.execute("SELECT * FROM limits WHERE user_id = ? AND category_id = ?",
                            (user_id, category_id)).fetchone()


def get_limits(user_id):
    with connection() as conn:
        return conn.execute("SELECT l.category_id, c.name AS category, l.amount FROM limits l "
                            "JOIN categories c ON c.id = l.category_id WHERE l.user_id = ? ORDER BY c.name",
                            (user_id,)).fetchall()


def delete_limit(user_id, category_id):
    with connection() as conn:
        conn.execute("DELETE FROM limits WHERE user_id = ? AND category_id = ?", (user_id, category_id))


# ---------- курсы, суммы, статистика ----------
def get_rates():
    with connection() as conn:
        return {r["currency"]: r["rate_rub"] for r in conn.execute("SELECT * FROM rates")}


def get_rates_updated():
    with connection() as conn:
        row = conn.execute("SELECT updated FROM rates WHERE currency = 'USD'").fetchone()
        return row["updated"] if row else ""


def set_rate(currency, rate, updated):
    with connection() as conn:
        conn.execute("INSERT INTO rates (currency, rate_rub, updated) VALUES (?, ?, ?) "
                     "ON CONFLICT (currency) DO UPDATE SET rate_rub = excluded.rate_rub, updated = excluded.updated",
                     (currency, rate, updated))


def get_spent(user_id, category_id, month):
    """Расходы категории за месяц 'ГГГГ-ММ' в рублях (по курсам из таблицы rates)."""
    with connection() as conn:
        rows = conn.execute("SELECT a.currency, SUM(o.amount) AS total FROM operations o "
                            "JOIN accounts a ON a.id = o.account_id "
                            "WHERE a.user_id = ? AND o.category_id = ? AND o.op_type = ? "
                            "AND o.is_deleted = 0 AND substr(o.op_date, 1, 7) = ? GROUP BY a.currency",
                            (user_id, category_id, EXPENSE, month)).fetchall()
    rates = get_rates()
    return round(sum(r["total"] * rates.get(r["currency"], 1.0) for r in rows), 2)


def sum_by_category(user_id, date_from=None, date_to=None):
    sql = ("SELECT c.name AS category, o.op_type, a.currency, SUM(o.amount) AS total FROM operations o "
           "JOIN accounts a ON a.id = o.account_id JOIN categories c ON c.id = o.category_id "
           "WHERE a.user_id = ? AND o.is_deleted = 0")
    params = [user_id]
    if date_from:
        sql += " AND o.op_date >= ?"
        params.append(date_from)
    if date_to:
        sql += " AND o.op_date <= ?"
        params.append(date_to)
    sql += " GROUP BY c.name, o.op_type, a.currency"
    with connection() as conn:
        return conn.execute(sql, params).fetchall()


def check_database():
    """Проверка целостности БД (ЛР 23): список найденных проблем, пустой — всё в порядке."""
    problems = []
    with connection() as conn:
        result = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            problems.append(f"integrity_check: {result}")
        for row in conn.execute("PRAGMA foreign_key_check"):
            problems.append(f"нарушена связь в таблице {row[0]}, строка {row[1]}")
    return problems
