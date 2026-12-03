@echo off
rem Starts Pulse Grid Desktop from source. Needs Python 3.9 or newer.
cd /d "%~dp0"
python -m pip install -r requirements.txt
rem The MP3 encoder is optional. If it fails to install, .wav export and everything else still work.
python -m pip install lameenc
python app.py
pause
