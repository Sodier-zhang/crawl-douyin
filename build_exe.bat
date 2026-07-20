@echo off
setlocal

cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv\Scripts\python.exe not found
  echo Create a Windows virtualenv first, then rerun this script.
  exit /b 1
)

set PLAYWRIGHT_BROWSERS_PATH=0

call ".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 exit /b 1

call ".venv\Scripts\python.exe" -m pip install -r requirements-build.txt
if errorlevel 1 exit /b 1

call ".venv\Scripts\python.exe" -m playwright install chromium
if errorlevel 1 exit /b 1

if exist "build" rmdir /s /q "build"
if exist "dist" rmdir /s /q "dist"

call ".venv\Scripts\python.exe" -m PyInstaller --clean --noconfirm "douyin_server.spec"
if errorlevel 1 exit /b 1

echo.
echo Build finished:
echo   dist\DouyinAutoReplyServer.exe
echo.
echo First login example:
echo   dist\DouyinAutoReplyServer.exe --login --user-id 1001
echo Run server example:
echo   dist\DouyinAutoReplyServer.exe --user-id 1001 --port 8899
