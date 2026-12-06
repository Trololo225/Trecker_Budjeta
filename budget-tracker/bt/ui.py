"""Графический интерфейс (tkinter): вход, операции, счета, лимиты, статистика, администрирование.

Интерфейс построен по сценариям из ЛР 7–8 и персонам из ЛР 4: быстрый ввод траты,
понятные кнопки, предупреждение о лимите сразу после сохранения (ЛР 18, 29, 32).
"""
import logging
import tkinter as tk
from datetime import date
from tkinter import filedialog, messagebox, ttk

from . import auth, config, db, security, services
from .config import EXPENSE, INCOME

COLORS = {"expense": "#b00020", "income": "#1b7f3b", "near": "#b26a00", "over": "#b00020"}
BAR_COLORS = ("#4c78a8", "#f58518", "#54a24b", "#e45756", "#72b7b2", "#b279a2", "#9d755d", "#bab0ac")
STATUS_TEXT = {"ok": "в норме", "near": "приближаетесь", "over": "превышен"}


def fmt_money(value, cur="RUB"):
    text = f"{value:,.2f}".replace(",", "\u00a0").replace(".", ",")
    return f"{text} {config.CURRENCY_SIGNS.get(cur, cur)}"


def fmt_amount(value):
    return f"{value:.2f}".replace(".", ",")


def show_date(iso):
    return f"{iso[8:10]}.{iso[5:7]}.{iso[:4]}"


class FormDialog(tk.Toplevel):
    """Универсальная форма. fields: key, label, kind (entry/password/combo), values, default, locked.

    on_submit(values) возвращает текст ошибки (форма остаётся открытой) или None (форма закрывается).
    Для списков в values есть также ключ '<key>_index' — номер выбранного пункта.
    """

    def __init__(self, master, title, fields, on_submit, submit_text="Сохранить"):
        super().__init__(master)
        self.title(title)
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        self.fields, self.on_submit, self.widgets = fields, on_submit, {}
        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        for row, field in enumerate(fields):
            ttk.Label(body, text=field["label"]).grid(row=row, column=0, sticky="w", pady=4, padx=(0, 12))
            kind = field.get("kind", "entry")
            if kind == "combo":
                widget = ttk.Combobox(body, values=field["values"], width=32,
                                      state="disabled" if field.get("locked") else "readonly")
                default = field.get("default")
                if default in field["values"]:
                    widget.set(default)
                elif field["values"]:
                    widget.current(0)
            else:
                widget = ttk.Entry(body, width=35, show="*" if kind == "password" else "")
                widget.insert(0, field.get("default", ""))
            widget.grid(row=row, column=1, pady=4)
            self.widgets[field["key"]] = widget
        self.error = tk.StringVar()
        ttk.Label(body, textvariable=self.error, foreground=COLORS["over"], wraplength=340).grid(
            row=len(fields), column=0, columnspan=2, sticky="w", pady=(4, 0))
        buttons = ttk.Frame(body)
        buttons.grid(row=len(fields) + 1, column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(buttons, text="Отмена", command=self.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(buttons, text=submit_text, command=self.submit).pack(side="right")
        self.bind("<Return>", lambda _e: self.submit())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.update_idletasks()
        top = master.winfo_toplevel()
        x = top.winfo_rootx() + (top.winfo_width() - self.winfo_width()) // 2
        y = top.winfo_rooty() + (top.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        first = self.widgets[fields[0]["key"]]
        first.focus_set()
        try:  # окно должно стать видимым, иначе захват фокуса не сработает
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass

    def values(self):
        result = {}
        for field in self.fields:
            widget = self.widgets[field["key"]]
            result[field["key"]] = widget.get()
            if field.get("kind") == "combo":
                result[field["key"] + "_index"] = widget.current()
        return result

    def submit(self):
        error = self.on_submit(self.values())
        if error:
            self.error.set(error)
        else:
            self.destroy()


class Tab(ttk.Frame):
    title = ""

    def __init__(self, main):
        super().__init__(main.notebook, padding=10)
        self.main = main
        self.user_id = main.user["id"]

    def make_tree(self, columns, widths, height=14, parent=None):
        """Таблица с прокруткой. parent — контейнер, в котором таблица будет размещена."""
        frame = ttk.Frame(parent or self)
        tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings", height=height)
        for (key, text), width in zip(columns, widths):
            tree.heading(key, text=text)
            tree.column(key, width=width, anchor="w")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        return frame, tree

    @staticmethod
    def selected(tree):
        chosen = tree.selection()
        return chosen[0] if chosen else None

    def refresh(self):
        raise NotImplementedError


class OperationsTab(Tab):
    title = "Операции"

    def __init__(self, main):
        super().__init__(main)
        self.rows, self.accounts = [], []
        bar = ttk.Frame(self)
        bar.pack(fill="x")
        ttk.Button(bar, text="Добавить расход", command=lambda: self.open_dialog(EXPENSE)).pack(side="left")
        ttk.Button(bar, text="Добавить доход", command=lambda: self.open_dialog(INCOME)).pack(side="left", padx=6)
        ttk.Button(bar, text="Изменить", command=self.edit).pack(side="left")
        ttk.Button(bar, text="Удалить", command=self.delete).pack(side="left", padx=6)
        ttk.Button(bar, text="Экспорт в CSV", command=self.export).pack(side="right")

        filt = ttk.LabelFrame(self, text="Фильтр", padding=6)
        filt.pack(fill="x", pady=8)
        self.account_combo = ttk.Combobox(filt, state="readonly", width=22)
        self.type_combo = ttk.Combobox(filt, state="readonly", width=10, values=["Все типы", EXPENSE, INCOME])
        self.type_combo.current(0)
        self.from_entry, self.to_entry = ttk.Entry(filt, width=11), ttk.Entry(filt, width=11)
        for widget, label in ((self.account_combo, "Счёт:"), (self.type_combo, "Тип:"),
                              (self.from_entry, "С (ДД.ММ.ГГГГ):"), (self.to_entry, "По:")):
            ttk.Label(filt, text=label).pack(side="left", padx=(8, 2))
            widget.pack(side="left")
        ttk.Button(filt, text="Применить", command=self.refresh).pack(side="left", padx=8)
        ttk.Button(filt, text="Сбросить", command=self.reset).pack(side="left")

        columns = [("date", "Дата"), ("account", "Счёт"), ("category", "Категория"),
                   ("type", "Тип"), ("amount", "Сумма"), ("comment", "Комментарий")]
        frame, self.tree = self.make_tree(columns, (90, 150, 150, 80, 120, 360))
        frame.pack(fill="both", expand=True)
        self.tree.tag_configure("expense", foreground=COLORS["expense"])
        self.tree.tag_configure("income", foreground=COLORS["income"])
        self.tree.bind("<Double-1>", lambda _e: self.edit())
        self.footer = ttk.Label(self)
        self.footer.pack(anchor="w", pady=(6, 0))

    def reset(self):
        self.account_combo.current(0)
        self.type_combo.current(0)
        self.from_entry.delete(0, "end")
        self.to_entry.delete(0, "end")
        self.refresh()

    def read_filters(self):
        index = self.account_combo.current()
        account_id = self.accounts[index - 1]["id"] if index > 0 else None
        op_type = self.type_combo.get() if self.type_combo.current() > 0 else None
        bounds = []
        for entry in (self.from_entry, self.to_entry):
            text = entry.get().strip()
            parsed = services.parse_date(text) if text else None
            if text and parsed is None:
                return None, services.ERROR_DATE_FORMAT
            bounds.append(parsed)
        return (account_id, op_type, bounds[0], bounds[1]), None

    def refresh(self):
        selected_name = self.account_combo.get()
        self.accounts = db.get_accounts(self.user_id)
        names = ["Все счета"] + [a["name"] for a in self.accounts]
        self.account_combo.configure(values=names)
        self.account_combo.set(selected_name if selected_name in names else names[0])
        filters, error = self.read_filters()
        self.tree.delete(*self.tree.get_children())
        if error:
            self.footer.configure(text=error)
            return
        self.rows = db.get_operations(self.user_id, *filters)
        income = expense = 0.0
        for o in self.rows:
            tag = "expense" if o["op_type"] == EXPENSE else "income"
            sign = "−" if tag == "expense" else "+"
            self.tree.insert("", "end", iid=str(o["id"]), tags=(tag,), values=(
                show_date(o["op_date"]), o["account"], o["category"], o["op_type"],
                f"{sign}{fmt_money(o['amount'], o['currency'])}", o["comment"] or ""))
            value = services.to_rub(o["amount"], o["currency"])
            income, expense = (income, expense + value) if tag == "expense" else (income + value, expense)
        self.footer.configure(text=f"Записей: {len(self.rows)}   ·   доходы {fmt_money(income)}   ·   "
                                   f"расходы {fmt_money(expense)}   (в пересчёте на рубли)")

    def open_dialog(self, op_type, op=None):
        accounts = self.accounts or db.get_accounts(self.user_id)
        categories = db.get_categories(op_type)
        if not accounts:
            messagebox.showinfo("Нет счетов", "Сначала добавьте счёт на вкладке «Счета».")
            return
        if not categories:
            messagebox.showinfo("Нет категорий", "Администратор ещё не добавил категории этого типа.")
            return
        account_labels = [f"{a['name']} ({a['currency']})" for a in accounts]
        category_names = [c["name"] for c in categories]
        default_account = default_category = None
        if op is not None:
            default_account = next((l for a, l in zip(accounts, account_labels) if a["id"] == op["account_id"]), None)
            default_category = next((c["name"] for c in categories if c["id"] == op["category_id"]), None)
        fields = [
            {"key": "account", "label": "Счёт", "kind": "combo", "values": account_labels,
             "default": default_account, "locked": op is not None},
            {"key": "amount", "label": "Сумма", "default": fmt_amount(op["amount"]) if op else ""},
            {"key": "category", "label": "Категория", "kind": "combo", "values": category_names,
             "default": default_category},
            {"key": "date", "label": "Дата (ДД.ММ.ГГГГ)",
             "default": show_date(op["op_date"] if op else date.today().isoformat())},
            {"key": "comment", "label": "Комментарий", "default": (op["comment"] or "") if op else ""},
        ]

        def submit(values):
            category_id = categories[values["category_index"]]["id"]
            if op is None:
                result = services.process_operation(
                    self.user_id, op_type, accounts[values["account_index"]]["id"], category_id,
                    values["amount"], values["date"], values["comment"])
            else:
                result = services.update_operation_checked(
                    self.user_id, op["id"], category_id, values["amount"], values["date"], values["comment"])
            if not result["ok"]:
                return result["error"]
            self.main.refresh_all()
            if result.get("warning"):
                text = result["warning"] + ("\n" + result["details"] if result.get("details") else "")
                self.after(150, lambda: messagebox.showwarning("Лимит по категории", text))
            return None

        title = ("Изменить " if op else "Добавить ") + ("расход" if op_type == EXPENSE else "доход")
        FormDialog(self, title, fields, submit, "Сохранить изменения" if op else
                   "Сохранить расход" if op_type == EXPENSE else "Сохранить доход")

    def current_operation(self):
        iid = self.selected(self.tree)
        if iid is None:
            messagebox.showinfo("Выберите операцию", "Сначала выделите операцию в списке.")
            return None
        operation = db.get_operation(int(iid))
        if operation is None:
            messagebox.showerror("Ошибка", services.ERROR_OP_NOT_FOUND)
            self.main.refresh_all()
        return operation

    def edit(self):
        operation = self.current_operation()
        if operation is not None:
            if operation["user_id"] != self.user_id:
                messagebox.showerror("Ошибка", services.ERROR_DENIED)
                return
            self.open_dialog(operation["op_type"], operation)

    def delete(self):
        operation = self.current_operation()
        if operation is None or not messagebox.askyesno("Удалить операцию?", "Удалить выбранную операцию?"):
            return
        result = services.delete_operation_checked(self.user_id, operation["id"])
        if not result["ok"]:
            messagebox.showerror("Ошибка", result["error"])
        self.main.refresh_all()

    def export(self):
        path = filedialog.asksaveasfilename(defaultextension=".csv", initialfile="operations.csv",
                                            filetypes=[("CSV (Excel)", "*.csv")])
        if path:
            try:
                services.export_operations_csv(path, self.rows)
            except OSError as err:
                logging.error("Экспорт CSV: %s", err)
                messagebox.showerror("Ошибка", "Не удалось сохранить файл.")
            else:
                messagebox.showinfo("Экспорт", f"Сохранено записей: {len(self.rows)}")


class AccountsTab(Tab):
    title = "Счета"

    def __init__(self, main):
        super().__init__(main)
        bar = ttk.Frame(self)
        bar.pack(fill="x")
        ttk.Button(bar, text="Добавить счёт", command=self.add).pack(side="left")
        ttk.Button(bar, text="Удалить счёт", command=self.delete).pack(side="left", padx=6)
        frame, self.tree = self.make_tree([("name", "Название"), ("currency", "Валюта"), ("balance", "Баланс")],
                                          (300, 100, 200))
        frame.pack(fill="both", expand=True, pady=8)
        self.footer = ttk.Label(self)
        self.footer.pack(anchor="w")

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for a in db.get_accounts(self.user_id):
            self.tree.insert("", "end", iid=str(a["id"]),
                             values=(a["name"], a["currency"], fmt_money(a["balance"], a["currency"])))
        self.footer.configure(text=f"Всего на всех счетах: {fmt_money(services.total_balance(self.user_id))}")

    def add(self):
        fields = [{"key": "name", "label": "Название"},
                  {"key": "currency", "label": "Валюта", "kind": "combo", "values": list(config.CURRENCIES)},
                  {"key": "balance", "label": "Начальный баланс", "default": "0"}]

        def submit(v):
            result = services.add_account_checked(self.user_id, v["name"], v["currency"], v["balance"])
            if result["ok"]:
                self.main.refresh_all()
                return None
            return result["error"]

        FormDialog(self, "Новый счёт", fields, submit, "Добавить счёт")

    def delete(self):
        iid = self.selected(self.tree)
        if iid is None:
            messagebox.showinfo("Выберите счёт", "Сначала выделите счёт в списке.")
            return
        if not messagebox.askyesno("Удалить счёт?", "Удалить выбранный счёт?"):
            return
        result = services.delete_account_checked(self.user_id, int(iid))
        if not result["ok"]:
            messagebox.showerror("Ошибка", result["error"])
        self.main.refresh_all()


class LimitsTab(Tab):
    title = "Лимиты"

    def __init__(self, main):
        super().__init__(main)
        bar = ttk.Frame(self)
        bar.pack(fill="x")
        ttk.Button(bar, text="Установить / изменить лимит", command=self.set_limit).pack(side="left")
        ttk.Button(bar, text="Удалить лимит", command=self.delete).pack(side="left", padx=6)
        self.caption = ttk.Label(self)
        self.caption.pack(anchor="w", pady=(8, 0))
        columns = [("category", "Категория"), ("limit", "Лимит на месяц"), ("spent", "Потрачено"),
                   ("share", "Использовано"), ("status", "Состояние")]
        frame, self.tree = self.make_tree(columns, (200, 150, 150, 110, 150))
        frame.pack(fill="both", expand=True, pady=8)
        self.tree.tag_configure("near", foreground=COLORS["near"])
        self.tree.tag_configure("over", foreground=COLORS["over"])
        ttk.Label(self, text=f"Предупреждение появляется при расходе от "
                             f"{int(config.LIMIT_WARNING_SHARE * 100)} % лимита. Суммы в рублях.").pack(anchor="w")

    def refresh(self):
        month = date.today().isoformat()[:7]
        self.caption.configure(text=f"Расходы за текущий месяц ({month[5:]}.{month[:4]})")
        self.tree.delete(*self.tree.get_children())
        for row in services.limits_overview(self.user_id, month):
            self.tree.insert("", "end", iid=str(row["category_id"]), tags=(row["status"],), values=(
                row["category"], fmt_money(row["amount"]), fmt_money(row["spent"]),
                f"{row['share'] * 100:.0f} %", STATUS_TEXT[row["status"]]))

    def set_limit(self):
        categories = db.get_categories(EXPENSE)
        if not categories:
            messagebox.showinfo("Нет категорий", "Администратор ещё не добавил категории расходов.")
            return
        names = [c["name"] for c in categories]
        chosen = self.selected(self.tree)
        default = next((c["name"] for c in categories if str(c["id"]) == chosen), None)
        current = db.get_limit(self.user_id, int(chosen)) if chosen else None
        fields = [{"key": "category", "label": "Категория расходов", "kind": "combo",
                   "values": names, "default": default},
                  {"key": "amount", "label": "Лимит на месяц, ₽",
                   "default": fmt_amount(current["amount"]) if current else ""}]

        def submit(v):
            result = services.set_limit_checked(self.user_id, categories[v["category_index"]]["id"], v["amount"])
            if result["ok"]:
                self.main.refresh_all()
                return None
            return result["error"]

        FormDialog(self, "Лимит по категории", fields, submit)

    def delete(self):
        chosen = self.selected(self.tree)
        if chosen is None:
            messagebox.showinfo("Выберите лимит", "Сначала выделите лимит в списке.")
        elif messagebox.askyesno("Удалить лимит?", "Удалить выбранный лимит?"):
            db.delete_limit(self.user_id, int(chosen))
            self.main.refresh_all()


class StatsTab(Tab):
    title = "Статистика"

    def __init__(self, main):
        super().__init__(main)
        self.bars = []
        bar = ttk.Frame(self)
        bar.pack(fill="x")
        ttk.Label(bar, text="Период:").pack(side="left")
        self.period = ttk.Combobox(bar, state="readonly", values=list(services.PERIODS), width=16)
        self.period.current(0)
        self.period.pack(side="left", padx=6)
        self.period.bind("<<ComboboxSelected>>", lambda _e: self.refresh())
        self.from_entry, self.to_entry = ttk.Entry(bar, width=11), ttk.Entry(bar, width=11)
        for widget, label in ((self.from_entry, "с"), (self.to_entry, "по")):
            ttk.Label(bar, text=label).pack(side="left", padx=(8, 2))
            widget.pack(side="left")
        ttk.Button(bar, text="Показать", command=self.refresh).pack(side="left", padx=8)
        self.summary = ttk.Label(self, font=("Segoe UI", 11, "bold"))
        self.summary.pack(anchor="w", pady=8)
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)
        frame, self.tree = self.make_tree([("category", "Категория"), ("type", "Тип"), ("sum", "Сумма"),
                                           ("share", "Доля")], (140, 70, 120, 60), parent=body)
        frame.grid(row=0, column=0, sticky="ns")
        self.canvas = tk.Canvas(body, highlightthickness=0, background="white")
        self.canvas.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        self.canvas.bind("<Configure>", lambda _e: self.draw())

    def refresh(self):
        name = self.period.get()
        if name == "Свой период":
            bounds = [services.parse_date(e.get()) if e.get().strip() else None
                      for e in (self.from_entry, self.to_entry)]
            if any(e.get().strip() and b is None for e, b in zip((self.from_entry, self.to_entry), bounds)):
                self.summary.configure(text=services.ERROR_DATE_FORMAT)
                return
            date_from, date_to = bounds
        else:
            date_from, date_to = services.period_range(name)
        stats = services.get_statistics(self.user_id, date_from, date_to)
        self.summary.configure(text=f"Доходы: {fmt_money(stats['income'])}     Расходы: "
                                    f"{fmt_money(stats['expense'])}     Итог: {fmt_money(stats['balance'])}")
        self.tree.delete(*self.tree.get_children())
        self.bars = []
        for category, op_type, total in stats["by_category"]:
            base = stats["expense"] if op_type == EXPENSE else stats["income"]
            share = total / base * 100 if base else 0
            self.tree.insert("", "end", values=(category, op_type, fmt_money(total), f"{share:.0f} %"))
            if op_type == EXPENSE:
                self.bars.append((category, total, share))
        self.draw()

    def draw(self):
        """Столбчатая диаграмма расходов по категориям."""
        canvas = self.canvas
        canvas.delete("all")
        width = canvas.winfo_width()
        if not self.bars:
            canvas.create_text(width // 2, 40, text="Нет расходов за выбранный период", fill="#666")
            return
        canvas.create_text(10, 14, anchor="w", text="Расходы по категориям", font=("Segoe UI", 11, "bold"))
        top_value = self.bars[0][1]
        bar_left, bar_max = 130, max(width - 130 - 150, 50)
        for i, (category, total, share) in enumerate(self.bars):
            y = 40 + i * 34
            canvas.create_text(10, y + 11, anchor="w", text=category[:16])
            length = max(bar_max * total / top_value, 2)
            canvas.create_rectangle(bar_left, y, bar_left + length, y + 22, fill=BAR_COLORS[i % len(BAR_COLORS)],
                                    outline="")
            canvas.create_text(bar_left + length + 8, y + 11, anchor="w",
                               text=f"{fmt_money(total)} ({share:.0f} %)")


class AdminTab(Tab):
    title = "Администрирование"

    def __init__(self, main):
        super().__init__(main)
        cats = ttk.LabelFrame(self, text="Справочник категорий", padding=8)
        cats.pack(fill="both", expand=True)
        bar = ttk.Frame(cats)
        bar.pack(fill="x")
        for text, command in (("Добавить категорию", self.add), ("Переименовать", self.rename),
                              ("Удалить", self.delete)):
            ttk.Button(bar, text=text, command=command).pack(side="left", padx=(0, 6))
        frame, self.tree = self.make_tree([("name", "Название"), ("type", "Тип")], (260, 100), height=8,
                                          parent=cats)
        frame.pack(fill="both", expand=True, pady=6)
        users = ttk.LabelFrame(self, text="Пользователи", padding=8)
        users.pack(fill="both", expand=True, pady=8)
        frame, self.users_tree = self.make_tree([("login", "Логин"), ("email", "Email"), ("role", "Роль")],
                                                (160, 240, 100), height=5, parent=users)
        frame.pack(fill="both", expand=True)
        ttk.Button(self, text="Проверить целостность базы данных", command=self.check_db).pack(anchor="w")

    def guard(self):
        try:
            auth.require_admin(self.main.user)
        except auth.PermissionDenied as err:
            messagebox.showerror("Ошибка", str(err))
            return False
        return True

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for c in db.get_categories():
            self.tree.insert("", "end", iid=str(c["id"]), values=(c["name"], c["type"]))
        self.users_tree.delete(*self.users_tree.get_children())
        for u in db.get_users():
            self.users_tree.insert("", "end", values=(u["login"], u["email"], u["role"]))

    def add(self):
        if not self.guard():
            return
        fields = [{"key": "name", "label": "Название (2–30 символов)"},
                  {"key": "type", "label": "Тип", "kind": "combo", "values": [EXPENSE, INCOME]}]

        def submit(v):
            result = services.add_category_checked(v["name"], v["type"])
            if result["ok"]:
                self.main.refresh_all()
                return None
            return result["error"]

        FormDialog(self, "Новая категория", fields, submit, "Добавить категорию")

    def rename(self):
        chosen = self.selected(self.tree)
        if chosen is None or not self.guard():
            if chosen is None:
                messagebox.showinfo("Выберите категорию", "Сначала выделите категорию в списке.")
            return
        current = db.get_category(int(chosen))

        def submit(v):
            result = services.rename_category_checked(int(chosen), v["name"])
            if result["ok"]:
                self.main.refresh_all()
                return None
            return result["error"]

        FormDialog(self, "Переименовать категорию", [{"key": "name", "label": "Название",
                                                      "default": current["name"]}], submit)

    def delete(self):
        chosen = self.selected(self.tree)
        if chosen is None:
            messagebox.showinfo("Выберите категорию", "Сначала выделите категорию в списке.")
            return
        if not self.guard() or not messagebox.askyesno("Удалить категорию?", "Удалить выбранную категорию?"):
            return
        result = services.delete_category_checked(int(chosen))
        if not result["ok"]:
            messagebox.showerror("Ошибка", result["error"])
        self.main.refresh_all()

    def check_db(self):
        problems = db.check_database()
        info = f"Файл базы: {db.DB_PATH}\nSHA-256: {security.file_hash(db.DB_PATH)}"
        if problems:
            messagebox.showwarning("Проверка базы данных", "Найдены проблемы:\n" + "\n".join(problems) + "\n\n" + info)
        else:
            messagebox.showinfo("Проверка базы данных", "Ошибок не найдено.\n\n" + info)


class LoginFrame(ttk.Frame):
    def __init__(self, app):
        super().__init__(app, padding=30)
        self.app = app
        card = ttk.Frame(self)
        card.place(relx=0.5, rely=0.42, anchor="center")
        ttk.Label(card, text="Трекер бюджета", style="Title.TLabel").pack(pady=(0, 4))
        ttk.Label(card, text="Учёт личных доходов и расходов").pack(pady=(0, 16))
        ttk.Label(card, text="Логин").pack(anchor="w")
        self.login = ttk.Entry(card, width=32)
        self.login.pack(pady=(0, 8))
        ttk.Label(card, text="Пароль").pack(anchor="w")
        self.password = ttk.Entry(card, width=32, show="*")
        self.password.pack(pady=(0, 8))
        self.error = tk.StringVar()
        ttk.Label(card, textvariable=self.error, foreground=COLORS["over"]).pack()
        ttk.Button(card, text="Войти", command=self.submit).pack(fill="x", pady=(6, 4))
        ttk.Button(card, text="Регистрация", command=self.register).pack(fill="x")
        ttk.Label(card, text="Тестовые входы: user_01 / user123, admin / admin123",
                  foreground="#666").pack(pady=(14, 0))
        self.login.focus_set()
        for entry in (self.login, self.password):   # Enter работает только в полях входа
            entry.bind("<Return>", lambda _e: self.submit())

    def submit(self):
        user = auth.check_login(self.login.get(), self.password.get())
        if user is None:
            self.error.set(auth.ERROR_LOGIN)
            return
        self.app.show_main(user)

    def register(self):
        fields = [{"key": "login", "label": "Логин (3–30 символов)"}, {"key": "email", "label": "Email"},
                  {"key": "password", "label": "Пароль (от 6 символов)", "kind": "password"},
                  {"key": "repeat", "label": "Повторите пароль", "kind": "password"}]

        def submit(v):
            if v["password"] != v["repeat"]:
                return "Пароли не совпадают"
            result = auth.register_user(v["login"], v["email"], v["password"])
            if not result["ok"]:
                return result["error"]
            self.login.delete(0, "end")
            self.login.insert(0, v["login"].strip())
            self.after(150, lambda: messagebox.showinfo("Регистрация", "Готово. Теперь войдите в систему."))
            return None

        FormDialog(self, "Регистрация", fields, submit, "Зарегистрироваться")


class MainFrame(ttk.Frame):
    def __init__(self, app, user):
        super().__init__(app)
        self.app, self.user = app, user
        header = ttk.Frame(self, padding=(12, 8))
        header.pack(fill="x")
        role = "администратор" if auth.is_admin(user) else "пользователь"
        ttk.Label(header, text=f"{user['login']} ({role})", style="Title.TLabel").pack(side="left")
        ttk.Button(header, text="Выйти", command=app.logout).pack(side="right")
        ttk.Button(header, text="Обновить курсы", command=self.update_rates).pack(side="right", padx=6)
        self.balance = ttk.Label(header, font=("Segoe UI", 11, "bold"))
        self.balance.pack(side="right", padx=16)
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=8)
        classes = [OperationsTab, AccountsTab, LimitsTab, StatsTab] + ([AdminTab] if auth.is_admin(user) else [])
        self.tabs = [cls(self) for cls in classes]
        for tab in self.tabs:
            self.notebook.add(tab, text=tab.title)
        self.notebook.bind("<<NotebookTabChanged>>", lambda _e: self.current_tab().refresh())
        self.status = ttk.Label(self, padding=(12, 4), foreground="#555")
        self.status.pack(fill="x")
        self.refresh_all()

    def current_tab(self):
        return self.tabs[self.notebook.index(self.notebook.select())]

    def refresh_all(self):
        self.balance.configure(text=f"Всего: {fmt_money(services.total_balance(self.user['id']))}")
        rates = db.get_rates()
        self.status.configure(text=f"Курсы к рублю: USD {rates.get('USD', 0):.2f} · EUR {rates.get('EUR', 0):.2f}"
                                   f"   (обновлено: {db.get_rates_updated()})")
        for tab in self.tabs:
            tab.refresh()

    def update_rates(self):
        self.configure(cursor="watch")
        self.update_idletasks()
        result = services.refresh_rates()
        self.configure(cursor="")
        if result["ok"]:
            messagebox.showinfo("Курсы валют", f"Курсы обновлены: {result['updated']}")
        else:
            messagebox.showwarning("Курсы валют", result["error"])
        self.refresh_all()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Трекер бюджета")
        self.geometry("1060x680")
        self.minsize(920, 600)
        try:  # иконка окна (.ico работает на Windows; в других системах просто пропускаем)
            self.iconbitmap(config.resource_path("assets/icon.ico"))
        except tk.TclError:
            pass
        style = ttk.Style(self)
        style.configure("Treeview", rowheight=26)
        style.configure("Title.TLabel", font=("Segoe UI", 15, "bold"))
        self.frame = None
        self.show_login()

    def swap(self, frame):
        if self.frame is not None:
            self.frame.destroy()
        self.frame = frame
        self.frame.pack(fill="both", expand=True)

    def show_login(self):
        self.swap(LoginFrame(self))

    def show_main(self, user):
        self.swap(MainFrame(self, user))

    def logout(self):
        self.show_login()

    def report_callback_exception(self, exc, value, tb):
        """Глобальный обработчик: подробности в app.log, пользователю — понятное сообщение (ЛР 20)."""
        logging.error("Непредвиденная ошибка", exc_info=(exc, value, tb))
        messagebox.showerror("Трекер бюджета", "Что-то пошло не так. Подробности записаны в файл app.log.")
