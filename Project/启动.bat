@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem 优先使用带 pywebview 的虚拟环境（桌面窗口模式）
set PY=C:\Users\admin\.workbuddy\binaries\python\envs\default\Scripts\python.exe
if not exist "%PY%" set PY=C:\Users\admin\.workbuddy\binaries\python\versions\3.13.12\python.exe
if not exist "%PY%" set PY=python
"%PY%" app.py
