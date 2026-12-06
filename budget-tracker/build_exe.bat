@echo off
chcp 65001 >nul
echo Установка PyInstaller...
python -m pip install --upgrade pyinstaller
echo Сборка...
python build.py
echo.
pause
