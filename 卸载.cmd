@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
title Bandizip Pro п╤ть
"%~dp0app\python\python.exe" "%~dp0app\uninstall.py"
echo.
pause
