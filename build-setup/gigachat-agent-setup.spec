# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['C:/Users/Лев/Documents/MultiTool/HomeChats/Chat-3/neon-demo/setup_app.py'],
    pathex=[],
    binaries=[],
    datas=[('C:/Users/Лев/Documents/MultiTool/HomeChats/Chat-3/neon-demo/dist/gigachat-agent-web.exe', '.'), ('C:/Users/Лев/Documents/MultiTool/HomeChats/Chat-3/neon-demo/assets/app.png', 'assets')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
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
    name='gigachat-agent-setup',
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
    icon=['C:/Users/Лев/Documents/MultiTool/HomeChats/Chat-3/neon-demo/assets/app.ico'],
)
