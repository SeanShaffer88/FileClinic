@echo off
REM Builds FileClinic.exe for Windows. Run from the repository root on a Windows machine.
REM Requires: Python 3.10+ with pip (the official python.org installer includes tkinter).

python -m pip install --upgrade pyinstaller tkinterdnd2 || exit /b 1
python -m PyInstaller --clean --noconfirm fileclinic.spec || exit /b 1

echo.
echo Built: dist\FileClinic\FileClinic.exe
echo Drag a file onto the window, or use Open. Text mode stays available from source:
echo   python -m fileclinic --cli ^<file^> --save-copy
