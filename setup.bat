@echo off
cd /d "%~dp0"
echo Installing the Python packages lolrec needs (this includes a private copy of ffmpeg for clips)...
py -m pip install --upgrade -r requirements.txt
if errorlevel 1 (
  echo.
  echo Something went wrong. Make sure Python is installed with "Add python.exe to PATH" ticked.
  pause
  exit /b 1
)
echo.
echo Done. Next: start viewer.bat, open Settings and enter your OBS password, then use recorder.bat when you play.
pause
