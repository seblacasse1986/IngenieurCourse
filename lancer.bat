@echo off
rem Lance l ingenieur de course (double-clic). Ajouter --lang en pour l anglais.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
"%LOCALAPPDATA%\Programs\Python\Python312\python.exe" -m ingenieur %*
if errorlevel 1 pause
