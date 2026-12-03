@echo off
rem Builds dist\PulseGrid.exe with PyInstaller. Run this on Windows with Python 3.9 or newer.
cd /d "%~dp0"
python -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto :fail
rem The MP3 encoder is optional: it is bundled only if it installs.
set LAME=
python -m pip install lameenc
python -c "import lameenc" 2>nul && set LAME=--collect-all lameenc
python -m PyInstaller --noconfirm --clean --onefile --name PulseGrid --add-data "static;static" --collect-all pedalboard %LAME% app.py
if errorlevel 1 goto :fail
echo.
echo Done. Your app is dist\PulseGrid.exe
echo A console window stays open while it runs so you can see errors. To hide it, add --noconsole to the PyInstaller line above.
pause
exit /b 0
:fail
echo.
echo Build failed. Scroll up to see why.
pause
exit /b 1
