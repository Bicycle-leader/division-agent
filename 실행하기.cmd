@echo off
setlocal DisableDelayedExpansion
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "LANDQA_PYTHON="
set "LANDQA_PY_ARGS="

for /d %%D in ("%ProgramFiles%\WindowsApps\OpenAI.CodexPrimaryRuntime*") do call :find_python "%%~fD\dependencies\python\python.exe"
if defined LANDQA_PYTHON goto run
for /f "delims=" %%P in ('where.exe python.exe 2^>nul') do call :find_python "%%P"
if defined LANDQA_PYTHON goto run
for /f "delims=" %%P in ('where.exe py.exe 2^>nul') do call :find_python "%%P" -3
if defined LANDQA_PYTHON goto run

chcp 65001 >nul
echo Python 3.9 이상을 찾을 수 없습니다. README.md의 실행 환경을 확인해 주세요.
pause
exit /b 1

:run
"%LANDQA_PYTHON%" %LANDQA_PY_ARGS% "%~dp0app.py" %*
set "LANDQA_EXIT=%errorlevel%"
if not "%LANDQA_EXIT%"=="0" if "%~1"=="" pause
exit /b %LANDQA_EXIT%

:find_python
if defined LANDQA_PYTHON exit /b 0
if not exist "%~1" exit /b 0
if /i "%~1"=="%LocalAppData%\Microsoft\WindowsApps\python.exe" exit /b 0
if /i "%~1"=="%LocalAppData%\Microsoft\WindowsApps\py.exe" exit /b 0
"%~1" %~2 -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
if errorlevel 1 exit /b 0
set "LANDQA_PYTHON=%~1"
set "LANDQA_PY_ARGS=%~2"
exit /b 0
