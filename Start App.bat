@echo off
title OneNote AI Assistant
echo Starting OneNote AI Assistant...
echo.
echo Do NOT close this window — it is the engine running the app.
echo You can MINIMIZE it. Close it only when you are done using the app.
echo.
cd /d "%~dp0"
streamlit run app.py
pause
