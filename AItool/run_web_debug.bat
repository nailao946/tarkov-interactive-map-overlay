@echo off
chcp 65001 >nul
cd /d "%~dp0Project"
set PY=C:\Users\admin\.workbuddy\binaries\python\envs\default\Scripts\python.exe
if not exist "%PY%" set PY=python
set TARKOV_PORT=8799
"%PY%" app.py --web
