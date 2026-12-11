@echo off
setlocal EnableExtensions
cd /d "%~dp0"

rem Builds dist\KiraPatch DS.exe: one file, no console, the UI bundled.
rem Needs Python with pywebview (requirements-gui.txt), Pillow and PyInstaller.

if not exist "packaging\app_entry.py" (
  echo [ERROR] Run this from the KiraPatch DS folder.
  pause
  exit /b 1
)

python tools\brand\build_icon.py
if errorlevel 1 (
  echo [ERROR] Could not make assets\logo.ico ^(is Pillow installed?^)
  pause
  exit /b 1
)

python packaging\version_info.py
if errorlevel 1 (
  echo [ERROR] Could not read the app version.
  pause
  exit /b 1
)

python -c "import webview" 2>nul
if errorlevel 1 (
  echo [ERROR] pywebview is not installed. Run: python -m pip install -r requirements-gui.txt
  pause
  exit /b 1
)

python -m PyInstaller --noconfirm --clean --onefile --windowed --name "KiraPatch DS" ^
  --icon assets\logo.ico --version-file build\version_info.txt --paths src --add-data "src\kirapatch_ds\ui;ui" packaging\app_entry.py
if errorlevel 1 (
  echo.
  echo [ERROR] Build failed.
  pause
  exit /b 1
)

echo.
echo [OK] Built: dist\KiraPatch DS.exe
pause
exit /b 0
