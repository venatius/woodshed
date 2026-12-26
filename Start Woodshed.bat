@echo off
title Woodshed
cd /d "%~dp0"
"%USERPROFILE%\.woodshed\venv\Scripts\python.exe" -W ignore run.py
if errorlevel 1 pause
