"""Точка входа: python main.py (или BudgetTracker.exe после сборки)."""
import logging
import tkinter as tk
from tkinter import messagebox

from bt import config, db, ui


def main():
    config.setup_logging()
    try:  # чёткое изображение на Windows с масштабированием экрана
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    try:
        db.init_db()
    except Exception:
        logging.exception("Не удалось открыть базу данных")
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Трекер бюджета", f"Не удалось открыть базу данных.\nПодробности: {config.LOG_PATH}")
        return
    ui.App().mainloop()


if __name__ == "__main__":
    main()
