# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_all

u2_datas, u2_binaries, u2_hiddenimports = collect_all('uiautomator2')

a = Analysis(
    ['afree_smart_gui.py'],
    pathex=[],
    binaries=u2_binaries,
    datas=[('afree_smart.py', '.')] + u2_datas,
    hiddenimports=u2_hiddenimports,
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
    [],
    exclude_binaries=True,
    name='AfreeSmart',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='AfreeSmart',
)
