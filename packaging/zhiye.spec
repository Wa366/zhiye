# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

SPEC_DIR = Path(SPECPATH).resolve()
ROOT = SPEC_DIR.parent
ASSETS = SPEC_DIR / "assets"

hiddenimports = sorted(
    set(
        collect_submodules("uvicorn")
        + collect_submodules("anyio")
        + collect_submodules("jieba")
        + collect_submodules("python_multipart")
        + collect_submodules("multipart")
        + collect_submodules("bs4")
        + collect_submodules("pypdf")
        + [
            "tkinter",
            "tkinter.messagebox",
            "tkinter.font",
            "certifi",
            "docx",
            "pptx",
            "lxml.etree",
            "lxml.html",
            "sqlite3",
        ]
    )
)

a = Analysis(
    [str(ROOT / "zhiye_desktop.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        (str(ROOT / "zhiye" / "static"), "zhiye/static"),
        (str(ASSETS), "assets"),
        (str(ROOT / "dist" / "zhiye-updater.exe"), "."),
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pytest",
        "_pytest",
        "playwright",
        "IPython",
        "tkinter.test",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="知页",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ASSETS / "zhiye.ico"),
    version=str(SPEC_DIR / "version_info.txt"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="知页",
)
