"""Общая подготовка: чистая временная база с тестовыми данными (ЛР 14)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bt import db  # noqa: E402


class DbTestCase(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.old_path, db.DB_PATH = db.DB_PATH, self.path
        db.init_db(seed=True)
        self.user = db.get_user_by_login("user_01")["id"]
        self.other = db.get_user_by_login("user_02")["id"]
        self.admin = db.get_user_by_login("admin")["id"]
        self.card = db.get_accounts(self.user)[0]["id"]          # «Основная карта»
        self.cat = {c["name"]: c["id"] for c in db.get_categories()}

    def tearDown(self):
        db.DB_PATH = self.old_path
        os.remove(self.path)

    def balance(self, account_id=None):
        return db.get_account(account_id or self.card)["balance"]
