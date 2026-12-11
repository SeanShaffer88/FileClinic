# PyInstaller spec for FileClinic.
# Build on Windows with:  pyinstaller --clean --noconfirm fileclinic.spec
# Produces dist/FileClinic/FileClinic.exe (a windowed GUI app).

from PyInstaller.utils.hooks import collect_submodules

a = Analysis(
    ["fileclinic_app.py"],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=collect_submodules("fileclinic") + ["tkinterdnd2"],
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="FileClinic",
    debug=False,
    strip=False,
    upx=False,
    console=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="FileClinic")
