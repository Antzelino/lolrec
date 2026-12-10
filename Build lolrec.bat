@echo off
rem Double-click to build dist\lolrec.exe from the code as it is now, and start it.
cd /d "%~dp0"

:check
tasklist /fi "imagename eq lolrec.exe" 2>nul | "%SystemRoot%\System32\find.exe" /i "lolrec.exe" >nul
if not errorlevel 1 (
  echo lolrec is running, so its exe cannot be replaced.
  echo Right-click its icon in the taskbar corner, choose "Quit lolrec", then press a key here.
  pause >nul
  goto check
)

py build.py
if errorlevel 1 (
  echo.
  echo The build failed - see above.
  pause
  exit /b 1
)

start "" "%~dp0dist\lolrec.exe"
echo.
echo Built and started the new lolrec.
pause
