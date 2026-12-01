@echo off
chcp 65001 >nul
py "%~dp0bridge.py" start
pause
