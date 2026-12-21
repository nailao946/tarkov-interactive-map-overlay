@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY=C:\Users\admin\.workbuddy\binaries\python\envs\default\Scripts\python.exe
if not exist "%PY%" set PY=python

echo [1/3] 清理旧的构建产物...
if exist build rd /s /q build
if exist dist rd /s /q dist

echo [2/3] 打包 exe（约 1-3 分钟）...
"%PY%" -m PyInstaller --noconfirm --clean TarkovMap.spec
if errorlevel 1 goto fail

echo [3/3] 复制到上一级目录（tarkov-map-app 根目录）...
copy /y dist\TarkovMap.exe ..\TarkovMap.exe >nul
if errorlevel 1 goto fail

echo 完成：..\TarkovMap.exe
pause
exit /b 0

:fail
echo 打包失败，请查看上面的错误信息。
pause
exit /b 1
