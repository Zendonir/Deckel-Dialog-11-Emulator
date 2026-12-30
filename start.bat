@echo off
rem Dialog-11-Emulator starten / start the emulator (Windows)
cd /d "%~dp0"
set PY=py -3
py -3 --version >nul 2>&1 || set PY=python
%PY% --version >nul 2>&1 || goto nopython
%PY% -m d11 %*
if errorlevel 1 pause
exit /b
:nopython
echo Python fehlt. Bitte von https://www.python.org/downloads/ installieren (64 Bit).
echo Python is missing. Please install it from https://www.python.org/downloads/ (64 bit).
pause
exit /b 1
