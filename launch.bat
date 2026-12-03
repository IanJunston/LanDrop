@echo off
rem 统一入口：打开控制台（启停服务、开关共享、改配置）
where pythonw >nul 2>&1
if errorlevel 1 (
  echo 没找到 pythonw，请先安装 Python 3 并把它加入 PATH。
  pause
  exit /b
)
start "" pythonw -X utf8 "%~dp0LanDrop.pyw"
