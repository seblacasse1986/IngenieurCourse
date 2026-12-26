@echo off
rem Ouvre la fenetre de reglages de l ingenieur de course (double-clic).
cd /d "%~dp0"
start "" "%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe" -m ingenieur.gui
