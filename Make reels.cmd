@echo off
rem Drag clips or a folder onto this file.
if "%~1"=="" (echo Drag clips or a folder onto this file.& pause & exit /b)
python -W ignore "%~dp0reel.py" make %*
pause
