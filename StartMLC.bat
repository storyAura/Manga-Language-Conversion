@echo off
rem MLC 启动器：双击启动图形界面；附加参数会透传，例如: StartMLC.bat doctor
rem 本文件必须保存为 ANSI(GBK) 编码 + CRLF 换行，cmd 才能正确解析中文
title MLC - Manga Language Conversion
cd /d "%~dp0"

echo 正在启动 MLC...
echo （本窗口显示运行日志，关闭它会连带退出 MLC）
echo.

where python >nul 2>nul
if errorlevel 1 goto TRY_PY
python -m mlc %*
goto CHECK

:TRY_PY
where py >nul 2>nul
if errorlevel 1 (
    echo [错误] 未找到 Python。请先安装 Python 3.9+，安装时勾选 "Add python.exe to PATH"
    echo        https://www.python.org/downloads/
    echo.
    pause
    exit /b 1
)
py -m mlc %*

:CHECK
if errorlevel 1 (
    echo.
    echo [提示] MLC 未能正常启动。可运行环境自检排查缺失的依赖:
    echo        python -m mlc doctor
    echo.
    pause
)