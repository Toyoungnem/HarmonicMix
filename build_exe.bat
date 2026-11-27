@echo off
setlocal
cd /d "%~dp0"

rem ------------------------------------------------------------------
rem  Harmonic Mix 2.1.0 - construction de l'executable Windows
rem  Sortie : dist\HarmonicMix.exe
rem ------------------------------------------------------------------

python --version
if errorlevel 1 (
    echo [ERREUR] Python est introuvable dans le PATH.
    pause
    exit /b 1
)

echo.
echo [1/3] Installation des dependances...
python -m pip install -r requirements.txt
if errorlevel 1 exit /b 1

python -m pip install pyinstaller
if errorlevel 1 exit /b 1

echo.
echo [2/3] Construction de HarmonicMix v2.1.0...
python -m PyInstaller --noconfirm --clean --windowed --onefile ^
  --name HarmonicMix ^
  --icon HarmonicMix.ico ^
  --add-data "HarmonicMix.ico;." ^
  --add-data "HarmonicMix.png;." ^
  --collect-all customtkinter ^
  --collect-all mutagen ^
  --exclude-module pytest ^
  app.py
if errorlevel 1 (
    echo [ERREUR] La construction a echoue.
    pause
    exit /b 1
)

echo.
echo [3/3] Termine.
echo Executable cree : dist\HarmonicMix.exe
pause
