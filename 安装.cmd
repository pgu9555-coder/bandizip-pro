@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
title Bandizip Pro °²×°
"%~dp0app\python\python.exe" "%~dp0app\install.py"
echo.
pause
