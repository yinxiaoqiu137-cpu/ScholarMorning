@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ================================================
echo   ScholarMorning 学者早报 · 自动拉取目标 Q1 期刊
echo ================================================
python -B run.py --open %*
echo.
pause
