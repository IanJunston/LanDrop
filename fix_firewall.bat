@echo off
title LanDrop - 修复防火墙
echo 正在为 TCP 8080 添加入站规则（需要管理员权限）...
echo.
netsh advfirewall firewall delete rule name="LanDrop 8080" >nul 2>&1
netsh advfirewall firewall add rule name="LanDrop 8080" dir=in action=allow protocol=TCP localport=8080 profile=any
echo.
echo 完成。可以关掉这个窗口，再从手机上重试。
pause
