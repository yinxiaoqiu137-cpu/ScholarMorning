@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ================================================
echo   Q1 学术日报 · 邮箱发信配置测试
echo ================================================
python -B run.py test-email
echo.
pause
