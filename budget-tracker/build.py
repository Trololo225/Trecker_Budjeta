"""Сборка «Трекер бюджета.exe»: python build.py (запускать на Windows)."""
import os

import PyInstaller.__main__

NAME = "Трекер бюджета"
os.chdir(os.path.dirname(os.path.abspath(__file__)))
PyInstaller.__main__.run([
    "main.py", "--noconfirm", "--clean", "--onefile", "--windowed",
    "--name", NAME,
    "--icon", os.path.join("assets", "icon.ico"),
    "--add-data", f"{os.path.join('assets', 'icon.ico')}{os.pathsep}assets",
])
print(f"\nГотово: dist/{NAME}.exe")
