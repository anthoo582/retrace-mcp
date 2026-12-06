@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
  py -3 app.py
) else (
  where python >nul 2>nul
  if %errorlevel%==0 (
    python app.py
  ) else (
    echo No encontre Python. Instala Python 3.10+ y marca "Add python.exe to PATH".
    pause
    exit /b 1
  )
)

if errorlevel 1 (
  echo.
  echo La app termino con error. Revisa app-error.log en esta carpeta.
  pause
)
endlocal
