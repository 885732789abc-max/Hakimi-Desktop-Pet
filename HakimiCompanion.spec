from pathlib import Path

root = Path(SPECPATH)
a = Analysis(
    [str(root / "run.py")],
    pathex=[str(root / "src")],
    datas=[
        (str(root / "assets"), "assets"),
        (str(root / "browser"), "browser"),
        (str(root / "docs"), "docs"),
    ],
    excludes=[
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineCore",
        "PySide6.QtMultimedia",
        "PySide6.QtQml",
        "PySide6.QtTest",
        "tkinter",
    ],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="HakimiCompanion",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(root / "assets/cat.ico"),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="HakimiCompanion",
)
