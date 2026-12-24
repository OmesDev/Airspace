@echo off
rem Double-click to start Airspace.
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" main.py
