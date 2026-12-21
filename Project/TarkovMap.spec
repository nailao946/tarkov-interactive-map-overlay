# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 打包配置：在 Project 目录下运行 `python -m PyInstaller TarkovMap.spec`
# 产物 dist/TarkovMap.exe 会被 build.bat 复制到上一级（tarkov-map-app 根目录）。

a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=[],
    datas=[('static', 'static'), ('data', 'data'), ('assets', 'assets')],
    hiddenimports=['boss_monitor', 'minimap_overlay'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'unittest', 'pydoc_data', 'test'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='TarkovMap',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
