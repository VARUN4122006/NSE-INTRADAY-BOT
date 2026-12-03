@echo off
setlocal

echo Starting TradeSim AI paper-trading stack...

where node >nul 2>nul
if errorlevel 1 (
  echo Node.js is required.
  exit /b 1
)

where python >nul 2>nul
if errorlevel 1 (
  echo Python is required.
  exit /b 1
)

start "TradeSim Backend" "%ComSpec%" /k "cd /d ""%~dp0backend"" && npm run dev"
start "TradeSim ML" "%ComSpec%" /k "cd /d ""%~dp0ml-service"" && call venv\Scripts\activate.bat && python -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload"
start "TradeSim Frontend" "%ComSpec%" /k "cd /d ""%~dp0frontend"" && npm run dev"

echo.
echo Backend:  http://localhost:5000
echo ML API:   http://localhost:8000
echo Frontend: http://localhost:3000
echo.
echo Paper-only mode is shown in the frontend. Stop the opened terminals to shut down.
endlocal
