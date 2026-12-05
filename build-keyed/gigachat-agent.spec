# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['C:/Users/A04D~1/AppData/Local/Temp/ga_keyed/gigachat_agent.py'],
    pathex=['C:/Users/A04D~1/AppData/Local/Temp/ga_keyed'],
    binaries=[],
    datas=[('C:/Users/Лев/Documents/MultiTool/HomeChats/Chat-3/neon-demo/programs/russian_trusted_root_ca.pem', '.'), ('C:/Users/Лев/Documents/MultiTool/HomeChats/Chat-3/neon-demo/programs/russian_trusted_sub_ca.pem', '.')],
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
    name='gigachat-agent',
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
