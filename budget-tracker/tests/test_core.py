import datetime
import json
import os
import sqlite3
import tempfile

from base import DbTestCase
from bt import auth, currency, db, security, services
from bt.config import EXPENSE, INCOME

TODAY = datetime.date.today().isoformat()


class SecurityAuthTests(DbTestCase):
    def test_hash_is_salted_and_verifiable(self):
        a, b = security.hash_password("secret1"), security.hash_password("secret1")
        self.assertNotEqual(a, b)
        self.assertTrue(security.verify_password("secret1", a))
        self.assertFalse(security.verify_password("other", a))
        self.assertFalse(security.verify_password("x", "мусор"))

    def test_login_ok_and_fail(self):                      # TC-06
        self.assertEqual(auth.check_login("admin", "admin123")["role"], "admin")
        self.assertEqual(auth.check_login("user_01", "user123")["role"], "user")
        self.assertIsNone(auth.check_login("admin", "неверный"))
        self.assertIsNone(auth.check_login("нет", "x"))
        self.assertIsNone(auth.check_login(None, None))

    def test_register(self):
        self.assertTrue(auth.register_user("student", "s@mail.ru", "pass123")["ok"])
        self.assertEqual(auth.check_login("student", "pass123")["role"], "user")
        self.assertFalse(auth.register_user("student", "s2@mail.ru", "pass123")["ok"])
        self.assertFalse(auth.register_user("ab", "s@mail.ru", "pass123")["ok"])
        self.assertFalse(auth.register_user("student2", "bad", "pass123")["ok"])
        self.assertFalse(auth.register_user("student2", "s@mail.ru", "123")["ok"])

    def test_require_admin(self):                          # TC-07
        auth.require_admin(auth.check_login("admin", "admin123"))
        with self.assertRaises(auth.PermissionDenied):
            auth.require_admin(auth.check_login("user_01", "user123"))
        with self.assertRaises(auth.PermissionDenied):
            auth.require_admin(None)


class DbTests(DbTestCase):
    def test_init_is_idempotent(self):
        db.init_db()
        self.assertEqual(len(db.get_users()), 3)

    def test_foreign_key_and_check(self):
        with self.assertRaises(sqlite3.IntegrityError):
            db.add_operation(9999, self.cat["Продукты"], 10, TODAY, EXPENSE)
        with self.assertRaises(sqlite3.IntegrityError):
            db.add_operation(self.card, self.cat["Продукты"], -5, TODAY, EXPENSE)

    def test_connection_closed_after_error(self):          # ошибка ЛР 20: database is locked
        with self.assertRaises(sqlite3.IntegrityError):
            db.add_category("Продукты", EXPENSE)
        self.assertGreater(db.add_category("Новая", EXPENSE), 0)

    def test_failed_insert_rolls_back_balance(self):
        before = self.balance()
        with self.assertRaises(sqlite3.IntegrityError):
            db.add_operation(self.card, 9999, 10, TODAY, EXPENSE)
        self.assertEqual(self.balance(), before)

    def test_check_database(self):
        self.assertEqual(db.check_database(), [])

    def test_file_hash_changes(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as f:
            f.write("a")
        h1 = security.file_hash(f.name)
        with open(f.name, "a") as g:
            g.write("b")
        self.assertNotEqual(h1, security.file_hash(f.name))
        os.remove(f.name)


class ParsingTests(DbTestCase):
    def test_parse_amount(self):
        for text, expected in [("450", 450.0), ("450,50", 450.5), (" 1 000 ", 1000.0), ("0.005", 0.01)]:
            self.assertEqual(services.parse_amount(text), expected)
        for bad in [None, "", "   ", "abc", "0", "-5", "nan", "inf", "1e99", "12abc"]:
            self.assertIsNone(services.parse_amount(bad), bad)

    def test_parse_date(self):
        self.assertEqual(services.parse_date("05.03.2026"), "2026-03-05")
        self.assertEqual(services.parse_date("2026-03-05"), "2026-03-05")
        self.assertIsNone(services.parse_date("32.01.2026"))
        self.assertIsNone(services.parse_date(""))

    def test_period_range(self):
        d = datetime.date(2026, 3, 15)
        self.assertEqual(services.period_range("Текущий месяц", d), ("2026-03-01", "2026-03-15"))
        self.assertEqual(services.period_range("Прошлый месяц", d), ("2026-02-01", "2026-02-28"))
        self.assertEqual(services.period_range("Прошлый месяц", datetime.date(2026, 1, 5)),
                         ("2025-12-01", "2025-12-31"))
        self.assertEqual(services.period_range("Текущий год", d), ("2026-01-01", "2026-03-15"))
        self.assertEqual(services.period_range("Всё время", d), (None, None))


class OperationTests(DbTestCase):
    def add(self, amount="450", cat="Продукты", date="", comment="", user=None, account=None,
            op_type=EXPENSE):
        return services.process_operation(user or self.user, op_type, account or self.card,
                                          self.cat[cat], amount, date, comment)

    def test_expense_decreases_balance(self):              # TC-01
        before = self.balance()
        result = self.add("450")
        self.assertTrue(result["ok"])
        self.assertEqual(self.balance(), round(before - 450, 2))
        self.assertEqual(result["balance"], self.balance())

    def test_income_increases_balance(self):
        before = self.balance()
        self.assertTrue(self.add("1000", "Зарплата", op_type=INCOME)["ok"])
        self.assertEqual(self.balance(), before + 1000)

    def test_bad_amount(self):                             # TC-02, TC-03
        count = len(db.get_operations(self.user))
        for bad in ["", "0", "-50", "abc"]:
            self.assertEqual(self.add(bad), {"ok": False, "error": services.ERROR_AMOUNT})
        self.assertEqual(len(db.get_operations(self.user)), count)

    def test_category_type_must_match(self):
        self.assertFalse(self.add("10", "Зарплата")["ok"])
        self.assertFalse(self.add("10", "Продукты", op_type=INCOME)["ok"])

    def test_foreign_account(self):
        foreign = db.get_accounts(self.other)
        self.assertEqual(foreign, [])
        admin_acc = db.get_accounts(self.admin)[0]["id"]
        self.assertEqual(self.add("10", account=admin_acc)["error"], services.ERROR_ACCOUNT)
        self.assertEqual(self.add("10", account=9999)["error"], services.ERROR_ACCOUNT)

    def test_dates(self):
        future = (datetime.date.today() + datetime.timedelta(days=1)).strftime("%d.%m.%Y")
        self.assertEqual(self.add("10", date=future)["error"], services.ERROR_DATE_FUTURE)
        self.assertEqual(self.add("10", date="не дата")["error"], services.ERROR_DATE_FORMAT)
        self.add("10", date="")
        self.assertEqual(db.get_operations(self.user)[0]["op_date"], TODAY)

    def test_comment_truncated(self):
        self.add("10", comment="я" * 500)
        self.assertEqual(len(db.get_operations(self.user)[0]["comment"]), 200)

    def test_limit_warning_near_and_over(self):            # TC-04, BUG-001
        r = self.add("7000")                               # 450 + 7000 = 7450 из 8000 (93 %)
        self.assertEqual(r["warning"], services.WARNING_NEAR)
        self.assertIn("8000.00", r["details"])
        r = self.add("1000")
        self.assertEqual(r["warning"], services.WARNING_OVER)
        self.assertTrue(r["ok"])                           # расход всё равно сохраняется

    def test_no_warning_below_threshold_or_without_limit(self):
        self.assertIsNone(self.add("100")["warning"])
        self.assertIsNone(self.add("100", "Здоровье")["warning"])

    def test_update_recalculates_balance(self):            # ЛР 17
        self.add("300")
        op = db.get_operations(self.user)[0]
        before = self.balance()
        r = services.update_operation_checked(self.user, op["id"], op["category_id"], "350", "", "уточнение")
        self.assertTrue(r["ok"])
        self.assertEqual(self.balance(), round(before - 50, 2))
        self.assertEqual(db.get_operation(op["id"])["comment"], "уточнение")

    def test_update_bad_amount(self):                      # BUG-002
        op = db.get_operations(self.user)[0]
        for bad in ["abc", "0", "-3", ""]:
            r = services.update_operation_checked(self.user, op["id"], op["category_id"], bad, "", "")
            self.assertEqual(r["error"], services.ERROR_AMOUNT)

    def test_update_missing_and_foreign(self):             # BUG-003, BUG-005
        op = db.get_operations(self.user)[0]
        self.assertEqual(services.update_operation_checked(self.user, 999, 1, "5", "", "")["error"],
                         services.ERROR_OP_NOT_FOUND)
        r = services.update_operation_checked(self.other, op["id"], op["category_id"], "5", "", "")
        self.assertEqual(r["error"], services.ERROR_DENIED)
        self.assertEqual(services.delete_operation_checked(self.other, op["id"])["error"],
                         services.ERROR_DENIED)
        self.assertIsNotNone(db.get_operation(op["id"]))

    def test_soft_delete_restores_balance(self):           # ЛР 17
        before = self.balance()
        self.add("300")
        op = db.get_operations(self.user)[0]
        self.assertTrue(services.delete_operation_checked(self.user, op["id"])["ok"])
        self.assertEqual(self.balance(), before)
        self.assertNotIn(op["id"], [o["id"] for o in db.get_operations(self.user)])
        with db.connection() as c:
            self.assertEqual(c.execute("SELECT is_deleted FROM operations WHERE id = ?",
                                       (op["id"],)).fetchone()[0], 1)
        self.assertEqual(services.delete_operation_checked(self.user, op["id"])["error"],
                         services.ERROR_OP_NOT_FOUND)

    def test_filters(self):
        self.add("10", "Зарплата", op_type=INCOME)
        self.assertTrue(all(o["op_type"] == INCOME for o in db.get_operations(self.user, op_type=INCOME)))
        self.assertEqual(db.get_operations(self.user, date_from="2999-01-01"), [])
        cash = db.get_accounts(self.user)[1]["id"]
        self.assertEqual(db.get_operations(self.user, account_id=cash), [])

    def test_save_failure_is_logged_not_raised(self):      # ЛР 20
        self.assertFalse(services.save_operation(self.card, None, 10, TODAY, EXPENSE, ""))


class AccountTests(DbTestCase):
    def test_add_account(self):
        self.assertTrue(services.add_account_checked(self.user, "Копилка", "RUB", "")["ok"])
        self.assertTrue(services.add_account_checked(self.user, "Dollars", "USD", "100,50")["ok"])
        self.assertFalse(services.add_account_checked(self.user, "Копилка", "RUB", "")["ok"])
        self.assertFalse(services.add_account_checked(self.user, "К", "RUB", "")["ok"])
        self.assertFalse(services.add_account_checked(self.user, "Йены", "JPY", "")["ok"])
        self.assertFalse(services.add_account_checked(self.user, "Минус", "RUB", "-5")["ok"])

    def test_delete_account_rules(self):                   # TC-08
        self.assertEqual(services.delete_account_checked(self.user, self.card)["error"],
                         services.ERROR_ACCOUNT_HAS_OPS)
        self.assertTrue(services.delete_account_checked(self.user, db.get_accounts(self.user)[1]["id"])["ok"])
        admin_acc = db.get_accounts(self.admin)[0]["id"]
        self.assertEqual(services.delete_account_checked(self.user, admin_acc)["error"],
                         services.ERROR_DENIED)
        self.assertEqual(services.delete_account_checked(self.user, 9999)["error"], services.ERROR_ACCOUNT)


class CategoryTests(DbTestCase):
    def test_name_boundaries(self):                        # ЛР 28, TC1–TC12
        cases = [("а", False), ("Ку", True), ("я" * 30, True), ("я" * 31, False), ("", False),
                 (None, False), ("   ", False), ("  Кино  ", True)]
        for name, ok in cases:
            self.assertEqual(services.add_category_checked(name, EXPENSE)["ok"], ok, repr(name))
        self.assertIn("Кино", [c["name"] for c in db.get_categories()])

    def test_type_and_duplicates(self):
        self.assertEqual(services.add_category_checked("Подарок", "Другое")["error"], services.ERROR_CAT_TYPE)
        self.assertEqual(services.add_category_checked("Продукты", EXPENSE)["error"], services.ERROR_CAT_EXISTS)
        self.assertEqual(services.add_category_checked("продукты", EXPENSE)["error"], services.ERROR_CAT_EXISTS)
        self.assertTrue(services.add_category_checked("Зарплата 2", INCOME)["ok"])

    def test_rename(self):
        cid = self.cat["Одежда"]
        self.assertTrue(services.rename_category_checked(cid, "Одежда и обувь")["ok"])
        self.assertTrue(services.rename_category_checked(cid, "Одежда и обувь")["ok"])  # то же имя
        self.assertEqual(services.rename_category_checked(cid, "Продукты")["error"], services.ERROR_CAT_EXISTS)
        self.assertEqual(services.rename_category_checked(9999, "Новое")["error"], services.ERROR_CAT_NOT_FOUND)

    def test_delete_used_and_unused(self):                 # ЛР 25
        self.assertEqual(services.delete_category_checked(self.cat["Продукты"])["error"], services.ERROR_CAT_USED)
        self.assertIsNotNone(db.get_limit(self.user, self.cat["Продукты"]))     # лимит не потерян
        self.assertTrue(services.delete_category_checked(self.cat["Развлечения"])["ok"])
        self.assertEqual(services.delete_category_checked(9999)["error"], services.ERROR_CAT_NOT_FOUND)

    def test_delete_category_with_limit_only(self):
        services.set_limit_checked(self.user, self.cat["Одежда"], "500")
        self.assertTrue(services.delete_category_checked(self.cat["Одежда"])["ok"])
        self.assertIsNone(db.get_limit(self.user, self.cat["Одежда"]))


class LimitStatsTests(DbTestCase):
    def test_set_limit(self):
        self.assertTrue(services.set_limit_checked(self.user, self.cat["Связь"], "700")["ok"])
        self.assertTrue(services.set_limit_checked(self.user, self.cat["Связь"], "900")["ok"])   # обновление
        self.assertEqual(db.get_limit(self.user, self.cat["Связь"])["amount"], 900)
        self.assertEqual(services.set_limit_checked(self.user, self.cat["Связь"], "0")["error"], services.ERROR_AMOUNT)
        self.assertFalse(services.set_limit_checked(self.user, self.cat["Зарплата"], "10")["ok"])

    def test_overview_status(self):
        services.process_expense(self.user, self.card, self.cat["Транспорт"], "2500", "", "")
        row = [r for r in services.limits_overview(self.user) if r["category"] == "Транспорт"][0]
        self.assertEqual(row["status"], "near")
        self.assertAlmostEqual(row["share"], (120 + 2500) / 3000)

    def test_statistics_and_currency(self):
        usd = db.add_account(self.user, "Dollars", "USD", 0)
        db.set_rate("USD", 100.0, "тест")
        services.process_expense(self.user, usd, self.cat["Одежда"], "10", "", "")
        st = services.get_statistics(self.user)
        self.assertEqual(st["income"], 30000)
        self.assertEqual(st["expense"], 120 + 450 + 1000)
        self.assertEqual(st["balance"], st["income"] - st["expense"])
        self.assertEqual(st["by_category"][0][0], "Зарплата")
        self.assertEqual(services.get_statistics(self.user, "2999-01-01", None)["income"], 0)
        self.assertEqual(services.total_balance(self.user), round(29430 + 3000 - 10 * 100, 2))

    def test_export_csv(self):
        path = tempfile.mktemp(suffix=".csv")
        services.export_operations_csv(path, db.get_operations(self.user))
        with open(path, encoding="utf-8-sig") as f:
            lines = f.read().splitlines()
        os.remove(path)
        self.assertEqual(lines[0], "Дата;Счёт;Категория;Тип;Сумма;Валюта;Комментарий")
        self.assertEqual(len(lines), 4)
        self.assertIn("450,00", "".join(lines))

    def test_rates(self):
        payload = {"Valute": {"USD": {"Nominal": 1, "Value": 91.5}, "EUR": {"Nominal": 1, "Value": 99.25}}}
        self.assertEqual(currency.parse_cbr(json.loads(json.dumps(payload))), {"USD": 91.5, "EUR": 99.25})
        old = currency.fetch_rates
        try:
            currency.fetch_rates = lambda: (_ for _ in ()).throw(OSError("нет сети"))
            self.assertEqual(services.refresh_rates()["error"], services.ERROR_RATES)
            self.assertEqual(db.get_rates()["USD"], 90.0)
            currency.fetch_rates = lambda: {"USD": 91.5, "EUR": 99.25}
            self.assertTrue(services.refresh_rates()["ok"])
            self.assertEqual(db.get_rates()["USD"], 91.5)
        finally:
            currency.fetch_rates = old


if __name__ == "__main__":
    import unittest
    unittest.main()
