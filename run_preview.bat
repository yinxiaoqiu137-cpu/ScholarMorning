@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ================================================
echo   Q1 学术日报 · 免费预览模式（不调用 AI、不改去重）
echo ================================================
python -m q1_digest --days 30 --no-llm --dry-run --open %*
echo.
pause
