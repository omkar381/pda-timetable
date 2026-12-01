@echo off
rem Double-click to start the timetable app. Add "-Lan" to allow other computers.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1" %*
pause
