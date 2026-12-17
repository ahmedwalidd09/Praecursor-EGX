# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for the native Praecursor Windows desktop app (one-dir windowed)."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files

SPEC_DIR = Path(SPECPATH).resolve()
REPO_ROOT = SPEC_DIR.parents[1]
ENTRY = REPO_ROOT / "src" / "praecursor" / "cli" / "desktop.py"
ICON_PATH = REPO_ROOT / "src" / "praecursor" / "desktop" / "resources" / "praecursor.ico"

datas = [
    (str(ICON_PATH), "praecursor/desktop/resources"),
    (str(SPEC_DIR / "THIRD_PARTY_NOTICES.txt"), "."),
]
datas += collect_data_files("tzdata")
datas += collect_data_files("certifi")

excludes = [
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQml",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "torch",
    "torchvision",
    "xgboost",
    "lightgbm",
    "sklearn",
    "scikit-learn",
    "scipy",
    "playwright",
    "fastapi",
    "uvicorn",
    "starlette",
    "matplotlib",
    "PIL",
    "IPython",
    "jupyter",
    "tkinter",
]

a = Analysis(
    [str(ENTRY)],
    pathex=[str(REPO_ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "praecursor.desktop.app",
        "praecursor.desktop.services.halan_live",
        "praecursor.desktop.services.intraday_scalp",
        "praecursor.desktop.services.claude_telda_bridge",
        "praecursor.reporting.workspace_snapshot",
        "praecursor.reporting.news",
        "praecursor.security.access_gate",
        "tzdata",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

# Filter out QtWebEngine or unwanted heavy DLLs if transitively matched
FORBIDDEN_FRAGMENTS = ("qt6webengine", "webengine", "opengl32sw")
a.binaries = [
    b for b in a.binaries if not any(frag in b[0].lower() for frag in FORBIDDEN_FRAGMENTS)
]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Praecursor",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ICON_PATH),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Praecursor",
)
