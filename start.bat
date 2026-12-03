@echo off
title LanDrop 服务
cd /d "%~dp0app"
echo 正在启动 LanDrop 网页服务（端口 8080）...
echo.
python -X utf8 server.py
echo.
echo 服务已停止。
pause
