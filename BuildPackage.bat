@echo off
rem MLC packager - creates a distributable zip under dist\
rem This file must be saved as ANSI(GBK) + CRLF. Keep this line ASCII-only.
title MLC 打包
cd /d "%~dp0"

echo 正在打包 MLC ...
echo.

where python >nul 2>nul
if errorlevel 1 goto TRY_PY
python tools\make_package.py
goto CHECK

:TRY_PY
where py >nul 2>nul
if errorlevel 1 (
    echo [错误] 未找到 Python，请先安装 Python 3.9+
    pause
    exit /b 1
)
py tools\make_package.py

:CHECK
echo.
if errorlevel 1 (
    echo [错误] 打包失败，请查看上方日志。
) else (
    echo 打包成功，文件在 dist 文件夹中。
)
pause